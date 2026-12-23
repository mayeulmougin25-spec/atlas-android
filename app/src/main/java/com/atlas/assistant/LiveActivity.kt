package com.atlas.assistant

import android.Manifest
import android.animation.ObjectAnimator
import android.animation.PropertyValuesHolder
import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.graphics.drawable.GradientDrawable
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Base64
import android.util.Size
import android.util.TypedValue
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import atlas.core.AtlasBrain
import atlas.core.Attachment
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors

/**
 * Atlas Live : la caméra filme la pièce, tu parles, Atlas regarde et te répond
 * à voix haute, puis t'écoute de nouveau, sans toucher l'écran.
 * À chaque phrase, Atlas reçoit une photo de ce que voit la caméra à cet instant.
 */
class LiveActivity : Activity() {

    private enum class Mode(val label: String) {
        STARTING("Démarrage…"), LISTENING("Je t'écoute"), LOOKING("Je regarde…"),
        SPEAKING("Je parle · touche le noyau pour m'interrompre"), PAUSED("En pause · touche le noyau pour reprendre"),
    }

    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private lateinit var prefs: Prefs
    private lateinit var brain: AtlasBrain
    private lateinit var tts: TextToSpeech

    private lateinit var preview: TextureView
    private lateinit var subtitle: TextView
    private lateinit var heard: TextView
    private lateinit var stateLabel: TextView
    private lateinit var ring: View
    private var ringAnim: ObjectAnimator? = null

    private var mode = Mode.STARTING
    private var active = false
    private var recognizer: SpeechRecognizer? = null
    private val turns = mutableListOf<Pair<Boolean, String>>()
    private val startedAt = System.currentTimeMillis()

    // Caméra
    private var facing = CameraCharacteristics.LENS_FACING_BACK
    private var camera: CameraDevice? = null
    private var camSession: CameraCaptureSession? = null
    private var camThread: HandlerThread? = null
    private var camHandler: Handler? = null

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = Color.BLACK
        window.navigationBarColor = Color.BLACK
        prefs = Prefs(this)
        val spend = Spend(this)
        // Même modèle que dans l'appli : Haiku de base, Opus ou Fable seulement si on les a choisis
        brain = AtlasBrain(apiKey = { prefs.apiKey }, tools = emptyList(), systemPrompt = ::systemPrompt,
            model = { AtlasSession.claudeModelFor(prefs.aiModel) },
            onCost = { m, usd, first -> spend.add(m, usd, first) })
        tts = TextToSpeech(this) { if (it == TextToSpeech.SUCCESS) tts.language = Locale.FRANCE }
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) { main.post { afterSpeech() } }
            @Deprecated("Deprecated in Java")
            override fun onError(id: String?) { main.post { afterSpeech() } }
        })
        buildUi()
    }

    private fun systemPrompt(): String {
        val now = SimpleDateFormat("EEEE d MMMM yyyy, HH:mm", Locale.FRANCE).format(Date())
        val who = prefs.userName.ifBlank { "ton créateur" }
        val memory = prefs.memory.takeIf { it.isNotEmpty() }?.joinToString("\n- ", "\nCe que tu sais sur lui :\n- ").orEmpty()
        return "Tu es Atlas, l'assistant personnel de $who (qui t'a créé), en mode Live. " +
            "Il te montre ce qui l'entoure avec la caméra de son téléphone et te parle à voix haute. " +
            "Chacun de ses messages est accompagné d'une photo de ce que voit la caméra au moment où il parle. " +
            "Ta réponse sera lue à voix haute : réponds en français, comme à l'oral, en 1 à 3 phrases courtes et naturelles. " +
            "Pas de listes, pas de markdown, pas d'émojis. Ne décris pas toute l'image si on ne te le demande pas : " +
            "réponds à ce qu'il dit, en t'appuyant sur ce que tu vois. Si l'image est floue ou trop sombre, dis-le simplement. " +
            "Nous sommes le $now.${prefs.profileBlock()}$memory"
    }

    // ===================================================================== //
    //  Interface
    // ===================================================================== //

    private fun buildUi() {
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = TextureView(this)
        root.addView(preview, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        // Haut : titre et fermeture, sur un léger dégradé pour rester lisible
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18), dp(36), dp(8), dp(28))
            background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                intArrayOf(Color.argb(200, 5, 8, 15), Color.TRANSPARENT))
        }
        top.addView(TextView(this).apply {
            text = android.text.SpannableString("ATLAS LIVE").apply {
                setSpan(android.text.style.ForegroundColorSpan(MainActivity.CYAN), 0, 5, 0)
                setSpan(android.text.style.ForegroundColorSpan(MainActivity.RED), 6, 10, 0)
            }
            textSize = 18f; letterSpacing = 0.3f; typeface = android.graphics.Typeface.DEFAULT_BOLD
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        top.addView(roundButton(R.drawable.ic_close, "Fermer", Color.argb(140, 15, 25, 42)) { finish() })
        root.addView(top, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.TOP))

        // Bas : sous-titres, noyau d'Atlas et boutons
        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(20), dp(60), dp(20), dp(26))
            background = GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP,
                intArrayOf(Color.argb(235, 5, 8, 15), Color.argb(150, 5, 8, 15), Color.TRANSPARENT))
        }
        heard = TextView(this).apply {
            setTextColor(MainActivity.MUTED); textSize = 14f; gravity = Gravity.CENTER
            maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.START
        }
        subtitle = TextView(this).apply {
            setTextColor(MainActivity.TEXT); textSize = 18f; gravity = Gravity.CENTER
            setLineSpacing(0f, 1.15f); setShadowLayer(8f, 0f, 1f, Color.BLACK)
            maxLines = 6; ellipsize = android.text.TextUtils.TruncateAt.END
        }
        bottom.addView(heard, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(6) })
        bottom.addView(subtitle, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(18) })

        val controls = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        controls.addView(roundButton(R.drawable.ic_switchcam, "Changer de caméra", Color.argb(160, 15, 25, 42)) { switchCamera() })
        controls.addView(core(), LinearLayout.LayoutParams(dp(112), dp(112)).apply { setMargins(dp(34), 0, dp(34), 0) })
        controls.addView(roundButton(R.drawable.ic_stop, "Arrêter le Live", Color.argb(200, 225, 29, 42)) { finish() })
        bottom.addView(controls)
        stateLabel = TextView(this).apply {
            setTextColor(MainActivity.CYAN); textSize = 12f; letterSpacing = 0.12f; gravity = Gravity.CENTER
            setPadding(0, dp(12), 0, 0)
        }
        bottom.addView(stateLabel, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        root.addView(bottom, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        setContentView(root)
        setMode(Mode.STARTING)

        preview.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(s: SurfaceTexture, w: Int, h: Int) { if (active) openCamera() }
            override fun onSurfaceTextureSizeChanged(s: SurfaceTexture, w: Int, h: Int) {}
            override fun onSurfaceTextureDestroyed(s: SurfaceTexture) = true
            override fun onSurfaceTextureUpdated(s: SurfaceTexture) {}
        }
    }

    /** Le noyau d'Atlas : l'emblème entouré d'un anneau qui respire selon ce qu'il fait. */
    private fun core() = FrameLayout(this).apply {
        ring = View(context)
        addView(ring, FrameLayout.LayoutParams(dp(104), dp(104), Gravity.CENTER))
        addView(FrameLayout(context).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE) }
            elevation = dp(6).toFloat()
            addView(ImageView(context).apply {
                setImageResource(R.drawable.atlas_emblem); scaleType = ImageView.ScaleType.FIT_CENTER
            }, FrameLayout.LayoutParams(dp(62), dp(62), Gravity.CENTER))
        }, FrameLayout.LayoutParams(dp(76), dp(76), Gravity.CENTER))
        contentDescription = "Noyau d'Atlas"
        setOnClickListener { onCoreTap() }
    }

    private fun roundButton(icon: Int, description: String, color: Int, onClick: () -> Unit) = ImageButton(this).apply {
        setImageResource(icon); contentDescription = description
        imageTintList = android.content.res.ColorStateList.valueOf(Color.WHITE)
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(color) }
        scaleType = ImageView.ScaleType.FIT_CENTER
        setPadding(dp(14), dp(14), dp(14), dp(14))
        layoutParams = LinearLayout.LayoutParams(dp(54), dp(54))
        setOnClickListener { onClick() }
    }

    private fun setMode(m: Mode) {
        mode = m
        stateLabel.text = m.label.uppercase(Locale.FRANCE)
        val (color, speed, grow) = when (m) {
            Mode.LISTENING -> Triple(MainActivity.CYAN, 1100L, 1.18f)
            Mode.LOOKING -> Triple(Color.WHITE, 450L, 1.1f)
            Mode.SPEAKING -> Triple(MainActivity.CYAN, 380L, 1.26f)
            Mode.PAUSED -> Triple(MainActivity.MUTED, 0L, 1f)
            Mode.STARTING -> Triple(MainActivity.MUTED, 900L, 1.08f)
        }
        stateLabel.setTextColor(if (m == Mode.PAUSED) MainActivity.MUTED else MainActivity.CYAN)
        ring.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(Color.argb(50, Color.red(color), Color.green(color), Color.blue(color)))
            setStroke(dp(3), color)
        }
        ringAnim?.cancel(); ring.scaleX = 1f; ring.scaleY = 1f; ring.alpha = 1f
        if (speed > 0) {
            ringAnim = ObjectAnimator.ofPropertyValuesHolder(ring,
                PropertyValuesHolder.ofFloat(View.SCALE_X, 0.92f, grow),
                PropertyValuesHolder.ofFloat(View.SCALE_Y, 0.92f, grow),
                PropertyValuesHolder.ofFloat(View.ALPHA, 1f, 0.55f)).apply {
                duration = speed; repeatCount = ValueAnimator.INFINITE; repeatMode = ValueAnimator.REVERSE; start()
            }
        }
    }

    // ===================================================================== //
    //  Déroulement
    // ===================================================================== //

    override fun onResume() {
        super.onResume()
        val missing = listOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
            .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) { requestPermissions(missing.toTypedArray(), 7); return }
        start()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (grantResults.isNotEmpty() && grantResults.all { it == PackageManager.PERMISSION_GRANTED }) start()
        else subtitle.text = "Atlas Live a besoin de la caméra et du micro. Autorise-les dans les paramètres d'Android."
    }

    private fun start() {
        if (active) return
        active = true
        AtlasSession.micGate?.pause()   // le mot d'activation libère le micro pendant le Live
        if (preview.isAvailable) openCamera()
        if (prefs.apiKey.isBlank()) {
            subtitle.text = "Le mode Live utilise Claude pour voir : ajoute ta clé API Claude dans les réglages d'Atlas."
            setMode(Mode.PAUSED); return
        }
        if (turns.isEmpty()) say("Je regarde. Montre-moi ce que tu veux et parle-moi.")
        else listen()
    }

    override fun onPause() {
        super.onPause()
        if (!active) return
        active = false
        stopListening(); tts.stop(); closeCamera()
        AtlasSession.micGate?.resume()
        if (mode != Mode.PAUSED) setMode(Mode.STARTING)
    }

    override fun onDestroy() {
        super.onDestroy()
        saveConversation()
        ringAnim?.cancel()
        runCatching { tts.shutdown() }
        worker.shutdownNow()
        camThread?.quitSafely()
    }

    private fun onCoreTap() {
        when (mode) {
            Mode.SPEAKING -> { tts.stop(); listen() }               // on coupe la parole à Atlas
            Mode.PAUSED -> if (prefs.apiKey.isNotBlank()) listen()
            Mode.LISTENING -> { stopListening(); setMode(Mode.PAUSED) }
            else -> {}
        }
    }

    private fun say(text: String) {
        subtitle.text = text
        setMode(Mode.SPEAKING)
        val r = runCatching { tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "live-" + System.nanoTime()) }
            .getOrDefault(TextToSpeech.ERROR)
        if (r != TextToSpeech.SUCCESS) main.postDelayed({ afterSpeech() }, 1500)
    }

    private fun afterSpeech() {
        if (active && mode == Mode.SPEAKING) listen()
    }

    private fun listen() {
        if (!active) return
        stopListening()
        val comp = AtlasSession.recognizerComponent(this)
        if (comp == null) { subtitle.text = "Aucun service de reconnaissance vocale trouvé (appli Google)."; setMode(Mode.PAUSED); return }
        setMode(Mode.LISTENING)
        heard.text = ""
        try {
            recognizer = SpeechRecognizer.createSpeechRecognizer(this, comp).apply {
                setRecognitionListener(listener)
                startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "fr-FR")
                    .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    .putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1200L))
            }
        } catch (e: Exception) {
            recognizer = null
            main.postDelayed({ if (active && mode == Mode.LISTENING) listen() }, 1500)
        }
    }

    private fun stopListening() {
        runCatching { recognizer?.destroy() }
        recognizer = null
    }

    private val listener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {}
        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) {
            if (mode == Mode.LISTENING) { val s = 1f + (rmsdB.coerceIn(0f, 10f) / 40f); ring.scaleX = s; ring.scaleY = s }
        }
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onEvent(eventType: Int, params: Bundle?) {}
        override fun onPartialResults(partial: Bundle?) {
            val t = partial?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
            if (t.isNotBlank()) heard.text = "« $t »"
        }
        override fun onResults(results: Bundle?) {
            val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty().trim()
            stopListening()
            if (text.isBlank()) { listen(); return }
            heard.text = "« $text »"
            ask(text)
        }
        override fun onError(error: Int) {
            stopListening()
            if (!active || mode != Mode.LISTENING) return
            // Silence ou service coupé : on réécoute simplement
            val delay = when (error) {
                SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> 150L
                SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> {
                    subtitle.text = "Connexion faible : je réessaie d'écouter…"; 2500L
                }
                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> {
                    subtitle.text = "Atlas n'a pas l'autorisation d'utiliser le micro."; setMode(Mode.PAUSED); return
                }
                else -> 700L
            }
            main.postDelayed({ if (active && mode == Mode.LISTENING) listen() }, delay)
        }
    }

    private fun ask(text: String) {
        setMode(Mode.LOOKING)
        val image = snapshot()
        val before = turns.toList()
        worker.execute {
            val reply = runCatching {
                brain.restore(before)   // la conversation en texte seul : seule la photo du moment est envoyée
                brain.ask(text, listOfNotNull(image))
            }.getOrElse { atlas.core.Reply("Oups, une erreur : ${it.javaClass.simpleName}", error = true) }
            main.post {
                if (!reply.error) { turns += true to text; turns += false to reply.text }
                if (active) say(reply.text) else subtitle.text = reply.text
            }
        }
    }

    /** Photo de ce que montre la caméra en ce moment, en taille raisonnable. */
    private fun snapshot(): Attachment.Image? {
        if (!preview.isAvailable || preview.width == 0) return null
        val w = 896
        val h = (w.toLong() * preview.height / preview.width).toInt().coerceIn(1, 2000)
        val bmp = runCatching { preview.getBitmap(w, h) }.getOrNull() ?: return null
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, 78, out)
        bmp.recycle()
        return Attachment.Image("camera.jpg", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP), "image/jpeg")
    }

    /** La conversation Live rejoint l'historique (et donc le PC). */
    private fun saveConversation() {
        if (turns.isEmpty()) return
        runCatching {
            val history = History(this)
            val title = "Atlas Live · " + SimpleDateFormat("d MMM HH:mm", Locale.FRANCE).format(Date(startedAt))
            history.save(history.newId(), turns.map { Entry(fromUser = it.first, text = it.second) }, title = title)
            AtlasSession.syncNow()
        }
    }

    // ===================================================================== //
    //  Caméra
    // ===================================================================== //

    private fun switchCamera() {
        facing = if (facing == CameraCharacteristics.LENS_FACING_BACK) CameraCharacteristics.LENS_FACING_FRONT
        else CameraCharacteristics.LENS_FACING_BACK
        closeCamera()
        if (active && preview.isAvailable) openCamera()
    }

    @SuppressLint("MissingPermission")
    private fun openCamera() {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        val texture = preview.surfaceTexture ?: return
        if (camThread == null) {
            camThread = HandlerThread("atlas-camera").also { it.start() }
            camHandler = Handler(camThread!!.looper)
        }
        try {
            val cm = getSystemService(CameraManager::class.java)
            val id = cm.cameraIdList.firstOrNull {
                cm.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == facing
            } ?: cm.cameraIdList.firstOrNull() ?: return
            val map = cm.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            val sizes = map?.getOutputSizes(SurfaceTexture::class.java)?.filter { it.width <= 1920 } ?: emptyList()
            val size = sizes.filter { it.width * 9 == it.height * 16 }.maxByOrNull { it.width }
                ?: sizes.maxByOrNull { it.width * it.height } ?: Size(1280, 720)
            texture.setDefaultBufferSize(size.width, size.height)
            fitPreview(size)
            cm.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(d: CameraDevice) {
                    if (!active) { d.close(); return }
                    camera = d; startPreview(d, Surface(texture))
                }
                override fun onDisconnected(d: CameraDevice) { d.close(); if (camera === d) camera = null }
                override fun onError(d: CameraDevice, error: Int) {
                    d.close(); if (camera === d) camera = null
                    main.post { subtitle.text = "La caméra n'a pas pu s'ouvrir (erreur $error)." }
                }
            }, camHandler)
        } catch (e: Exception) {
            subtitle.text = "La caméra n'a pas pu s'ouvrir : ${e.javaClass.simpleName}."
        }
    }

    @Suppress("DEPRECATION")
    private fun startPreview(d: CameraDevice, surface: Surface) {
        try {
            val request = d.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                addTarget(surface)
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
            }.build()
            d.createCaptureSession(listOf(surface), object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(s: CameraCaptureSession) {
                    camSession = s
                    runCatching { s.setRepeatingRequest(request, null, camHandler) }
                }
                override fun onConfigureFailed(s: CameraCaptureSession) {
                    main.post { subtitle.text = "La caméra n'a pas pu démarrer." }
                }
            }, camHandler)
        } catch (e: Exception) {
            main.post { subtitle.text = "La caméra n'a pas pu démarrer : ${e.javaClass.simpleName}." }
        }
    }

    /** Remplit l'écran sans déformer l'image (comme l'appareil photo). */
    private fun fitPreview(size: Size) {
        val vw = preview.width.toFloat(); val vh = preview.height.toFloat()
        if (vw == 0f || vh == 0f) return
        val cw = size.height.toFloat(); val ch = size.width.toFloat()   // téléphone tenu droit
        val scale = maxOf(vw / cw, vh / ch)
        preview.setTransform(Matrix().apply { setScale(cw * scale / vw, ch * scale / vh, vw / 2, vh / 2) })
    }

    private fun closeCamera() {
        runCatching { camSession?.close() }; camSession = null
        runCatching { camera?.close() }; camera = null
    }
}
