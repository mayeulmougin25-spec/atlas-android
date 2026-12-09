package com.atlas.assistant

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import org.json.JSONObject
import org.vosk.LibVosk
import org.vosk.LogLevel
import org.vosk.Model
import org.vosk.Recognizer
import org.vosk.SpeakerModel
import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.io.File
import java.net.URL
import java.util.zip.ZipInputStream

/**
 * Écoute en continu le mot « Atlas », directement sur le téléphone (sans
 * internet) grâce à Vosk. Quand il l'entend, il passe la main à AtlasSession.
 */
class WakeWordService : Service(), AtlasSession.MicGate {

    companion object {
        private const val CHANNEL = "atlas_wake"
        private const val NOTIF_ID = 1
        private const val MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip"
        private const val MODEL_DIR = "vosk-model-small-fr-0.22"
        private const val SPK_URL = "https://alphacephei.com/vosk/models/vosk-model-spk-0.4.zip"
        private const val SPK_DIR = "vosk-model-spk-0.4"
        private const val SAMPLE_RATE = 16000
        private const val MIN_CONF = 0.92

        /** « atlas » + des mots courants qui « absorbent » les autres paroles. */
        private val GRAMMAR = org.json.JSONArray(listOf(
            "atlas", "ok atlas", "[unk]",
            "à", "la", "le", "les", "las", "là", "a", "as", "un", "une", "de", "des", "du", "et", "est",
            "il", "elle", "on", "je", "tu", "nous", "vous", "ils", "ça", "ce", "qui", "que", "quoi",
            "pas", "plus", "oui", "non", "bon", "bah", "alors", "voilà", "salut", "merci", "attends",
            "allez", "classe", "glace", "place", "tasse", "classe", "atlantique", "atelier", "attaque",
            "à la", "allô", "hélas", "lasse", "tas", "ta", "tes", "toi", "moi", "là-bas", "matelas",
            "palace", "atlas ok", "chat", "va", "fait", "faire", "dit", "dire", "vois", "voir", "bien",
            "très", "trop", "aussi", "mais", "donc", "car", "avec", "pour", "dans", "sur", "comme",
        ).distinct()).toString()

        fun start(ctx: Context) {
            if (ctx.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) !=
                android.content.pm.PackageManager.PERMISSION_GRANTED) return
            if (Battery.saving(ctx) && !enrollRequested) return   // économie de batterie : pas d'écoute permanente
            // Android peut refuser (appli en arrière-plan...) : on ne plante pas pour autant
            try {
                ctx.startForegroundService(Intent(ctx, WakeWordService::class.java))
            } catch (_: Exception) {
            }
        }

        /** L'écran des réglages suit l'enregistrement de la voix ici : (nombre fait, message). */
        @Volatile var enrollListener: ((Int, String) -> Unit)? = null
        @Volatile var enrollRequested = false
        const val ENROLL_COUNT = 5

        @Volatile private var instance: WakeWordService? = null

        fun requestEnroll(ctx: Context) {
            enrollRequested = true
            val running = instance
            if (running != null && running.listenThread != null) running.main.post { running.startEnroll() }
            else start(ctx)   // l'enregistrement commencera dès que l'écoute sera prête
        }

        fun cancelEnroll() {
            enrollRequested = false
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, WakeWordService::class.java))
        }
    }

    private val main = Handler(Looper.getMainLooper())
    private var model: Model? = null
    private var spkModel: SpeakerModel? = null
    private val enrolled = mutableListOf<DoubleArray>()
    /** Le fil qui écoute le micro (null = pas d'écoute). */
    @Volatile private var listenThread: Thread? = null
    private var paused = false
    private var lastTrigger = 0L
    @Volatile private var destroyed = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "Écoute du mot « Atlas »", NotificationManager.IMPORTANCE_LOW)
        )
        val micOk = checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        // Sans micro, ou si Android refuse l'écoute en arrière-plan, on s'arrête proprement
        if (!micOk || !runCatching { goForeground("Préparation…") }.isSuccess) {
            destroyed = true
            stopSelf()
            return
        }
        AtlasSession.micGate = this
        instance = this
        // Économie de batterie (mode auto) : on coupe l'écoute dès que la batterie devient faible
        // ou que l'économiseur d'Android s'active.
        val f = android.content.IntentFilter().apply {
            addAction(Intent.ACTION_BATTERY_CHANGED)
            addAction(android.os.PowerManager.ACTION_POWER_SAVE_MODE_CHANGED)
        }
        runCatching {
            if (Build.VERSION.SDK_INT >= 33) registerReceiver(batteryWatch, f, RECEIVER_NOT_EXPORTED)
            else registerReceiver(batteryWatch, f)
        }
        LibVosk.setLogLevel(LogLevel.WARNINGS)
        Thread { loadModel() }.start()
    }

    // Pas de redémarrage automatique : Android l'interdit en arrière-plan pour le micro
    // (c'était une cause de plantage). L'écoute reprend à la prochaine ouverture d'Atlas.
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_NOT_STICKY

    private val batteryWatch = object : android.content.BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (!destroyed && !enrollRequested && Battery.saving(c)) stopSelf()
        }
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(batteryWatch) }
        destroyed = true
        if (instance === this) instance = null
        if (AtlasSession.micGate === this) AtlasSession.micGate = null
        stopListening()
        runCatching { model?.close() }; model = null
        runCatching { spkModel?.close() }; spkModel = null
        super.onDestroy()
    }

    private fun goForeground(text: String) {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        val n = Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_atlas)
            .setContentTitle("Atlas AI")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } else {
            startForeground(NOTIF_ID, n)
        }
    }

    private fun updateNotification(text: String) = main.post {
        if (destroyed) return@post
        try {
            val nm = getSystemService(NotificationManager::class.java)
            val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
            nm.notify(NOTIF_ID, Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_atlas).setContentTitle("Atlas AI").setContentText(text)
                .setContentIntent(open).setOngoing(true).build())
        } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ //
    //  Modèle vocal (téléchargé une seule fois)
    // ------------------------------------------------------------------ //
    private fun loadModel() {
        try {
            val dir = File(filesDir, MODEL_DIR)
            if (!File(dir, "am").exists()) {
                updateNotification("Téléchargement du modèle vocal (≈ 40 Mo)…")
                download(filesDir, MODEL_URL, MODEL_DIR)
            }
            val m = Model(dir.absolutePath)
            if (destroyed) { m.close(); return }
            model = m
            // Modèle qui reconnaît QUI parle (≈ 13 Mo) : facultatif, Atlas marche sans
            spkModel = runCatching {
                val sd = File(filesDir, SPK_DIR)
                if (!File(sd, "mfcc.conf").exists()) {
                    updateNotification("Téléchargement du modèle de voix (≈ 13 Mo)…")
                    download(filesDir, SPK_URL, SPK_DIR)
                }
                SpeakerModel(sd.absolutePath)
            }.getOrElse {
                runCatching { File(filesDir, SPK_DIR).deleteRecursively() }
                null
            }
            main.post { startListening() }
        } catch (e: Throwable) {
            // Modèle abîmé (téléchargement coupé...) : on l'efface pour le retélécharger la prochaine fois
            runCatching { File(filesDir, MODEL_DIR).deleteRecursively() }
            updateNotification("Erreur : ${e.message}. Réessaie depuis les réglages.")
        }
    }

    private fun download(finalTarget: File, url: String, dirName: String) {
        // On décompresse dans un dossier temporaire : un téléchargement coupé ne laisse pas de modèle abîmé
        val target = File(finalTarget, "vosk-tmp").apply { deleteRecursively(); mkdirs() }
        ZipInputStream(URL(url).openStream().buffered()).use { zip ->
            var entry = zip.nextEntry
            while (entry != null) {
                val out = File(target, entry.name)
                if (!out.canonicalPath.startsWith(target.canonicalPath)) throw SecurityException("Archive invalide")
                if (entry.isDirectory) out.mkdirs() else {
                    out.parentFile?.mkdirs()
                    out.outputStream().use { zip.copyTo(it) }
                }
                entry = zip.nextEntry
            }
        }
        val done = File(finalTarget, dirName)
        done.deleteRecursively()
        if (!File(target, dirName).renameTo(done)) throw java.io.IOException("Installation du modèle impossible")
        target.deleteRecursively()
    }

    // ------------------------------------------------------------------ //
    //  Écoute
    // ------------------------------------------------------------------ //
    private fun startListening() {
        val m = model ?: return
        if (destroyed || paused || listenThread != null) return
        val rec = try {
            // On cherche « atlas » au milieu de mots courants « leurres » : une phrase
            // quelconque (vidéo, conversation) tombe sur les leurres et non sur « atlas ».
            Recognizer(m, SAMPLE_RATE.toFloat(), GRAMMAR).apply {
                setWords(true)
                spkModel?.let { setSpeakerModel(it) }
            }
        } catch (e: Exception) {
            updateNotification("Erreur du modèle vocal : ${e.message}"); return
        }
        val t = Thread({ listenLoop(rec) }, "atlas-ecoute").apply { isDaemon = true }
        listenThread = t
        t.start()
        updateNotification("Dis « Atlas » pour me parler")
        if (enrollRequested) startEnroll()
    }

    // ------------------------------------------------------------------ //
    //  Enregistrement de ta voix
    // ------------------------------------------------------------------ //
    private fun startEnroll() {
        enrolled.clear()
        if (spkModel == null) {
            enrollRequested = false
            enrollListener?.invoke(-1, "Le modèle de reconnaissance de voix n'a pas pu être téléchargé. " +
                "Vérifie ta connexion, puis réessaie.")
            return
        }
        enrollListener?.invoke(0, "Dis « Atlas » clairement, puis attends une seconde.")
    }

    private fun enrollSample(spk: DoubleArray) {
        enrolled += spk
        val n = enrolled.size
        if (n < ENROLL_COUNT) {
            enrollListener?.invoke(n, "Bien ! Encore ${ENROLL_COUNT - n} fois : dis « Atlas ».")
            return
        }
        // Ressemblance moyenne entre tes enregistrements : sert de référence pour le seuil
        val sims = mutableListOf<Double>()
        for (i in enrolled.indices) for (j in i + 1 until enrolled.size) sims += cosine(enrolled[i], enrolled[j])
        val prefs = AtlasSession.prefs
        prefs.voiceprint = enrolled.toList()
        prefs.voiceRef = sims.average().toFloat()
        prefs.voiceMatch = true
        enrollRequested = false
        enrollListener?.invoke(n, "C'est enregistré. Atlas ne réagira plus qu'à ta voix.")
    }

    private fun cosine(a: DoubleArray, b: DoubleArray): Double {
        if (a.size != b.size || a.isEmpty()) return 0.0
        var dot = 0.0; var na = 0.0; var nb = 0.0
        for (i in a.indices) { dot += a[i] * b[i]; na += a[i] * a[i]; nb += b[i] * b[i] }
        return if (na == 0.0 || nb == 0.0) 0.0 else dot / Math.sqrt(na * nb)
    }

    /**
     * Notre propre boucle d'écoute. Si le micro est pris par une autre appli
     * ou coupé par Android, on s'arrête proprement et on réessaie plus tard,
     * au lieu de faire planter Atlas.
     */
    @SuppressLint("MissingPermission")
    private fun listenLoop(rec: Recognizer) {
        val me = Thread.currentThread()
        var recorder: AudioRecord? = null
        var failed = false
        try {
            val min = AudioRecord.getMinBufferSize(SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            if (min <= 0) throw java.io.IOException("micro indisponible")
            val chunk = maxOf(min / 2, SAMPLE_RATE / 5)          // environ 0,2 s de son
            recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, chunk * 4))
            if (recorder.state != AudioRecord.STATE_INITIALIZED) throw java.io.IOException("micro occupé")
            recorder.startRecording()
            val buf = ShortArray(chunk)
            while (listenThread === me && !destroyed) {
                val n = recorder.read(buf, 0, buf.size)
                if (n < 0) { failed = true; break }               // micro coupé : on réessaiera
                if (n == 0) continue
                // Seulement les phrases terminées (pas les bouts de phrase en cours)
                if (rec.acceptWaveForm(buf, n)) {
                    val json = rec.result
                    if (json.contains("atlas")) main.post { check(json) }
                }
            }
        } catch (t: Throwable) {
            failed = true
        } finally {
            runCatching { recorder?.stop() }
            runCatching { recorder?.release() }
            runCatching { rec.close() }
        }
        main.post {
            if (listenThread === me) {
                listenThread = null
                if (failed && !destroyed && !paused) {
                    updateNotification("Micro occupé, je réessaie…")
                    main.postDelayed({ startListening() }, 3000)
                }
            }
        }
    }

    private fun stopListening() {
        val t = listenThread ?: return
        listenThread = null
        t.interrupt()
        runCatching { t.join(600) }   // on laisse le micro se libérer avant que Google le prenne
    }

    override fun pause() {
        paused = true
        stopListening()
    }

    override fun resume() {
        paused = false
        main.postDelayed({ startListening() }, 300)
    }

    private fun check(json: String) {
        val obj = runCatching { JSONObject(json) }.getOrNull() ?: return
        val arr = obj.optJSONArray("result") ?: return
        val words = (0 until arr.length()).map { arr.getJSONObject(it) }.filter { it.optString("word") != "[unk]" }
        val spk = obj.optJSONArray("spk")?.let { v -> DoubleArray(v.length()) { v.getDouble(it) } }

        // Enregistrement de la voix en cours : on collecte, on ne réveille pas Atlas
        if (enrollRequested) {
            val ok = words.any { it.optString("word") == "atlas" && it.optDouble("conf", 0.0) >= 0.7 }
            if (ok && spk != null && spk.isNotEmpty()) enrollSample(spk)
            return
        }

        val prefs = AtlasSession.prefs
        val level = prefs.wakeSensitivity.coerceIn(0, 2)
        val first = words.indexOfFirst { it.optString("word") == "atlas" }
        if (first < 0) return
        val startsWithAtlas = first == 0 || (first == 1 && words[0].optString("word") == "ok")
        val conf = words[first].optDouble("conf", 0.0)
        val accepted = when (level) {
            // Faible : il faut dire « Atlas » tout seul (puis attendre le bip), avec une grande certitude
            0 -> startsWithAtlas && words.size <= first + 1 && conf >= 0.97
            1 -> startsWithAtlas && conf >= 0.94
            else -> startsWithAtlas && conf >= 0.88
        }
        if (!accepted) return
        // Si une vidéo ou de la musique joue sur le téléphone, on ignore (c'est elle qui parle)
        if (getSystemService(android.media.AudioManager::class.java).isMusicActive) return

        // Reconnaissance de ta voix
        val print = prefs.voiceprint
        if (prefs.voiceMatch && print.isNotEmpty() && spkModel != null) {
            if (spk == null || spk.isEmpty()) return
            val score = print.maxOf { cosine(it, spk) }
            val ref = prefs.voiceRef.toDouble().takeIf { it > 0.1 } ?: 0.6
            val factor = when (level) { 0 -> 0.85; 1 -> 0.75; else -> 0.65 }
            val threshold = (ref * factor).coerceIn(0.3, 0.9)
            prefs.lastVoiceScore = "ressemblance %.2f, seuil %.2f → %s".format(
                java.util.Locale.FRANCE, score, threshold, if (score >= threshold) "accepté" else "refusé")
            if (score < threshold) return
        }

        val now = System.currentTimeMillis()
        if (now - lastTrigger < 3000) return
        lastTrigger = now
        onWake()
    }

    private fun onWake() {
        if (destroyed) return
        pause()
        // Si possible on affiche Atlas à l'écran, sinon on écoute en arrière-plan
        if (Settings.canDrawOverlays(this) && runCatching {
            startActivity(AssistActivity.intent(this))
        }.isSuccess) {
            // Atlas s'affiche et écoute
        } else {
            AtlasSession.startListening()
        }
    }
}
