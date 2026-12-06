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
import org.vosk.android.RecognitionListener
import org.vosk.android.SpeechService
import java.io.File
import java.net.URL
import java.util.zip.ZipInputStream

/**
 * Écoute en continu le mot « Atlas », directement sur le téléphone (sans
 * internet) grâce à Vosk. Quand il l'entend, il passe la main à AtlasSession.
 */
class WakeWordService : Service(), RecognitionListener, AtlasSession.MicGate {

    companion object {
        private const val CHANNEL = "atlas_wake"
        private const val NOTIF_ID = 1
        private const val MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip"
        private const val MODEL_DIR = "vosk-model-small-fr-0.22"

        fun start(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, WakeWordService::class.java))
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, WakeWordService::class.java))
        }
    }

    private val main = Handler(Looper.getMainLooper())
    private var model: Model? = null
    private var speech: SpeechService? = null
    private var paused = false
    private var lastTrigger = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "Écoute du mot « Atlas »", NotificationManager.IMPORTANCE_LOW)
        )
        goForeground("Préparation…")
        AtlasSession.micGate = this
        LibVosk.setLogLevel(LogLevel.WARNINGS)
        Thread { loadModel() }.start()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        if (AtlasSession.micGate === this) AtlasSession.micGate = null
        speech?.shutdown(); speech = null
        model?.close(); model = null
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
        try { goForeground(text) } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ //
    //  Modèle vocal (téléchargé une seule fois)
    // ------------------------------------------------------------------ //
    private fun loadModel() {
        try {
            val dir = File(filesDir, MODEL_DIR)
            if (!File(dir, "am").exists()) {
                updateNotification("Téléchargement du modèle vocal (≈ 40 Mo)…")
                download(filesDir)
            }
            model = Model(dir.absolutePath)
            main.post { startListening() }
        } catch (e: Exception) {
            updateNotification("Erreur : ${e.message}. Réessaie depuis les réglages.")
        }
    }

    private fun download(target: File) {
        ZipInputStream(URL(MODEL_URL).openStream().buffered()).use { zip ->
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
    }

    // ------------------------------------------------------------------ //
    //  Écoute
    // ------------------------------------------------------------------ //
    private fun startListening() {
        val m = model ?: return
        if (paused || speech != null) return
        try {
            // Grammaire réduite : on ne cherche que « atlas », le reste est ignoré
            val rec = Recognizer(m, 16000f, "[\"atlas\", \"ok atlas\", \"[unk]\"]")
            speech = SpeechService(rec, 16000f).also { it.startListening(this) }
            updateNotification("Dis « Atlas » pour me parler")
        } catch (e: Exception) {
            updateNotification("Micro indisponible : ${e.message}")
        }
    }

    private fun stopListening() {
        speech?.shutdown()
        speech = null
    }

    override fun pause() {
        paused = true
        stopListening()
    }

    override fun resume() {
        paused = false
        main.postDelayed({ startListening() }, 300)
    }

    private fun check(json: String?, key: String) {
        val text = runCatching { JSONObject(json ?: "{}").optString(key) }.getOrDefault("")
        if (!text.contains("atlas")) return
        val now = System.currentTimeMillis()
        if (now - lastTrigger < 3000) return
        lastTrigger = now
        onWake()
    }

    private fun onWake() {
        pause()
        // Si possible on affiche Atlas à l'écran, sinon on écoute en arrière-plan
        if (Settings.canDrawOverlays(this)) {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .putExtra(MainActivity.EXTRA_LISTEN, true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            )
        } else {
            AtlasSession.startListening()
        }
    }

    override fun onPartialResult(hypothesis: String?) = check(hypothesis, "partial")
    override fun onResult(hypothesis: String?) = check(hypothesis, "text")
    override fun onFinalResult(hypothesis: String?) = check(hypothesis, "text")
    override fun onError(exception: Exception?) {
        stopListening(); main.postDelayed({ startListening() }, 2000)
    }
    override fun onTimeout() {
        stopListening(); startListening()
    }
}
