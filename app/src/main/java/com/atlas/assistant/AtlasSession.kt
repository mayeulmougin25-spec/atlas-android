package com.atlas.assistant

import android.annotation.SuppressLint
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognitionService
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import atlas.core.AtlasBrain
import atlas.core.Reply
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors

/** Une ligne de la conversation affichée à l'écran. */
data class Entry(
    val fromUser: Boolean,
    val text: String,
    val actions: List<String> = emptyList(),
    val confirmId: String? = null,
    val error: Boolean = false,
    var answered: Boolean = false,
)

enum class State(val label: String) {
    IDLE("En ligne"), LISTENING("Je t'écoute…"), THINKING("Réflexion…"), SPEAKING("Atlas parle…")
}

/** Partagé par l'écran, le mot d'activation et le bouton assistant. */
@SuppressLint("StaticFieldLeak")
object AtlasSession {
    lateinit var app: Context
    lateinit var prefs: Prefs
    private lateinit var brain: AtlasBrain
    private lateinit var tts: TextToSpeech

    val entries = mutableListOf<Entry>()
    var state = State.IDLE
        private set

    /** L'écran s'abonne ici pour se rafraîchir. */
    val listeners = mutableSetOf<() -> Unit>()

    /** Le service de mot d'activation libère / reprend le micro grâce à ça. */
    interface MicGate { fun pause(); fun resume() }
    var micGate: MicGate? = null

    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private var recognizer: SpeechRecognizer? = null
    private var voiceMode = false          // la conversation en cours se fait à la voix
    private var awaitingYesNo: String? = null
    private var afterSpeech: (() -> Unit)? = null

    fun init(context: Context) {
        app = context.applicationContext
        prefs = Prefs(app)
        brain = AtlasBrain(
            apiKey = { prefs.apiKey },
            tools = PhoneTools(app, prefs).all(),
            systemPrompt = ::systemPrompt,
        )
        tts = TextToSpeech(app) { status ->
            if (status == TextToSpeech.SUCCESS) tts.language = Locale.FRANCE
        }
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) = main.post { speechFinished() }.let {}
            @Deprecated("Deprecated in Java")
            override fun onError(id: String?) = main.post { speechFinished() }.let {}
        })
    }

    private fun systemPrompt(): String {
        val now = SimpleDateFormat("EEEE d MMMM yyyy, HH:mm", Locale.FRANCE).format(Date())
        val who = if (prefs.userName.isNotBlank()) " Le propriétaire de ce téléphone est ${prefs.userName} : c'est ton créateur et administrateur, il t'a conçu et programmé." else " Le propriétaire de ce téléphone est ton créateur et administrateur."
        val pc = if (prefs.pcUrl.isNotBlank()) "Tu peux aussi agir sur son PC Windows avec l'outil ask_pc."
        else "Le PC n'est pas encore relié : si on te demande d'agir sur le PC, explique qu'il faut renseigner son adresse dans les réglages."
        val memory = prefs.memory
        return buildString {
            append("Tu es Atlas, l'assistant personnel de l'utilisateur, installé sur son téléphone Android Samsung.$who\n")
            append("Personnalité : efficace, chaleureux, une pointe d'humour discret, loyal. Tu parles français et tu tutoies.\n")
            append("Tes réponses sont lues à voix haute : une à trois phrases courtes et naturelles, sans listes, ")
            append("sans Markdown, sans émojis, sauf si on te demande un texte détaillé.\n")
            append("Agis directement avec tes outils pour les demandes claires (alarme, minuteur, musique, appli, GPS...). ")
            append("Pour un appel ou un SMS, appelle directement l'outil : l'application demande elle-même la confirmation à l'utilisateur. ")
            append("Une fois l'action faite, confirme-la en une phrase. Pour l'actualité, la météo ou une info récente, utilise la recherche web.\n")
            append(pc).append("\n")
            append("Mémorise avec remember les informations durables importantes (prénom, proches, préférences).\n")
            append("Date et heure : $now.")
            if (memory.isNotEmpty()) append("\n\nCe que tu sais sur l'utilisateur :\n- ").append(memory.joinToString("\n- "))
        }
    }

    private fun notifyUi() = listeners.toList().forEach { it() }

    private fun setState(s: State) {
        state = s; notifyUi()
    }

    // ===================================================================== //
    //  Entrées
    // ===================================================================== //

    /** Commande tapée au clavier : réponse affichée (et lue si demandé). */
    fun send(text: String, viaVoice: Boolean = false) {
        val t = text.trim()
        if (t.isEmpty() || state == State.THINKING) return
        voiceMode = viaVoice
        entries += Entry(fromUser = true, text = t)
        setState(State.THINKING)
        worker.execute {
            val reply = brain.ask(t)
            main.post { handleReply(reply) }
        }
    }

    fun confirm(entry: Entry, approved: Boolean) {
        val id = entry.confirmId ?: return
        entry.answered = true
        awaitingYesNo = null
        setState(State.THINKING)
        worker.execute {
            val reply = brain.confirm(id, approved)
            main.post { handleReply(reply) }
        }
    }

    fun reset() {
        brain.reset(); entries.clear(); awaitingYesNo = null; notifyUi()
    }

    /** Écoute une phrase au micro (bouton, assistant ou mot d'activation). */
    fun startListening() {
        main.post {
            tts.stop()
            micGate?.pause()
            voiceMode = true
            beep()
            val comp = recognizerComponent(app)
            if (comp == null) {
                addAtlas("Aucun service de reconnaissance vocale trouvé. Installe ou mets à jour l'appli Google.", error = true)
                endVoiceTurn(); return@post
            }
            recognizer?.destroy()
            recognizer = SpeechRecognizer.createSpeechRecognizer(app, comp).apply {
                setRecognitionListener(listener)
                startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "fr-FR")
                    .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true))
            }
            setState(State.LISTENING)
        }
    }

    var partialText: String = ""
        private set

    private val listener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {}
        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) {}
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onEvent(eventType: Int, params: Bundle?) {}
        override fun onPartialResults(partialResults: Bundle?) {
            partialText = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: ""
            notifyUi()
        }
        override fun onResults(results: Bundle?) {
            partialText = ""
            val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
            if (text.isBlank()) { endVoiceTurn(); return }
            val pendingConfirm = awaitingYesNo
            if (pendingConfirm != null) {
                val entry = entries.lastOrNull { it.confirmId == pendingConfirm && !it.answered }
                val answer = yesNo(text)
                if (entry != null && answer != null) {
                    entries += Entry(fromUser = true, text = text)
                    confirm(entry, answer); return
                }
                awaitingYesNo = null
            }
            send(text, viaVoice = true)
        }
        override fun onError(error: Int) {
            partialText = ""
            if (error != SpeechRecognizer.ERROR_NO_MATCH && error != SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                addAtlas("Erreur de reconnaissance vocale ($error).", error = true)
            }
            endVoiceTurn()
        }
    }

    private fun yesNo(text: String): Boolean? {
        val t = text.lowercase(Locale.FRANCE)
        val yes = listOf("oui", "ouais", "vas-y", "vas y", "ok", "d'accord", "confirme", "c'est bon", "go", "envoie", "appelle")
        val no = listOf("non", "annule", "stop", "laisse tomber", "pas")
        return when {
            no.any { Regex("\\b${Regex.escape(it)}\\b").containsMatchIn(t) } -> false
            yes.any { t.contains(it) } -> true
            else -> null
        }
    }

    // ===================================================================== //
    //  Réponses
    // ===================================================================== //

    private fun handleReply(r: Reply) {
        entries += Entry(fromUser = false, text = r.text, actions = r.actions, confirmId = r.confirmId, error = r.error)
        if (!voiceMode) { setState(State.IDLE); return }

        when {
            r.confirmId != null -> {
                awaitingYesNo = r.confirmId
                speak("${r.confirmDescription?.let { describeForVoice(it) } ?: r.text} Je confirme ?") { startListening() }
            }
            r.text.trim().endsWith("?") -> speak(r.text) { startListening() }  // Atlas pose une question
            else -> speak(r.text) { endVoiceTurn() }
        }
    }

    private fun describeForVoice(desc: String): String = when {
        desc.startsWith("send_sms") -> "J'envoie ce SMS : " + desc.substringAfter("message = ").substringBeforeLast(")") + ", à " +
            desc.substringAfter("contact = ").substringBefore(",") + "."
        desc.startsWith("call") -> "J'appelle " + desc.substringAfter("contact = ").substringBefore(")") + "."
        else -> "Action demandée : $desc."
    }

    private fun addAtlas(text: String, error: Boolean = false) {
        entries += Entry(fromUser = false, text = text, error = error); notifyUi()
    }

    private fun speak(text: String, then: () -> Unit) {
        afterSpeech = then
        setState(State.SPEAKING)
        val r = tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "atlas-" + System.nanoTime())
        if (r != TextToSpeech.SUCCESS) speechFinished()
    }

    private fun speechFinished() {
        val next = afterSpeech
        afterSpeech = null
        next?.invoke() ?: endVoiceTurn()
    }

    private fun endVoiceTurn() {
        recognizer?.destroy(); recognizer = null
        voiceMode = false
        setState(State.IDLE)
        micGate?.resume()
    }

    fun stopAll() {
        tts.stop(); afterSpeech = null; endVoiceTurn()
    }

    private fun beep() {
        try {
            val tone = ToneGenerator(AudioManager.STREAM_MUSIC, 60)
            tone.startTone(ToneGenerator.TONE_PROP_BEEP, 120)
            main.postDelayed({ tone.release() }, 400)
        } catch (_: RuntimeException) {
        }
    }

    /**
     * Le service de reconnaissance vocale à utiliser (celui de Google en
     * priorité). On évite le nôtre : il ne fait que relayer vers celui-ci.
     */
    fun recognizerComponent(ctx: Context): ComponentName? {
        val services = ctx.packageManager
            .queryIntentServices(Intent(RecognitionService.SERVICE_INTERFACE), 0)
            .map { ComponentName(it.serviceInfo.packageName, it.serviceInfo.name) }
            .filter { it.packageName != ctx.packageName }
        return services.firstOrNull { it.packageName == "com.google.android.googlequicksearchbox" }
            ?: services.firstOrNull { it.packageName == "com.google.android.tts" }
            ?: services.firstOrNull { it.packageName.contains("google") }
            ?: services.firstOrNull()
    }
}
