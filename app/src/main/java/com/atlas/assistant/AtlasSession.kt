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
    /** Images à afficher (adresse dans la Galerie ou fichier). */
    val images: List<String> = emptyList(),
    /** Message venu du PC, gardé tel quel pour le lui renvoyer sans rien perdre. */
    val extra: String? = null,
)

enum class State(val label: String) {
    IDLE("En ligne"), LISTENING("Je t'écoute…"), THINKING("Réflexion…"), SPEAKING("Atlas parle…")
}

/** Partagé par l'écran, le mot d'activation et le bouton assistant. */
@SuppressLint("StaticFieldLeak")
object AtlasSession {
    lateinit var app: Context
    lateinit var prefs: Prefs
    lateinit var spend: Spend
    private lateinit var brain: AtlasBrain
    private lateinit var tts: TextToSpeech
    lateinit var history: History
        private set
    lateinit var phoneTools: PhoneTools
        private set

    /** Identifiant de la conversation en cours (pour l'historique). */
    var currentId: String = ""
        private set
    private val turnImages = java.util.Collections.synchronizedList(mutableListOf<String>())
    private val io = Executors.newSingleThreadExecutor()
    private val syncer = Executors.newSingleThreadExecutor()
    private lateinit var sync: Sync
    @Volatile private var syncQueued = false
    /** Augmente à chaque fois que la synchro avec le PC a changé quelque chose. */
    @Volatile var syncVersion = 0
    /** Change quand la conversation affichée a été rechargée depuis le PC. */
    @Volatile var convVersion = 0
        private set

    /** Rapport complet du dernier plantage (copié par un appui long). */
    var crashReport: String? = null
        private set

    val entries = mutableListOf<Entry>()
    var state = State.IDLE
        private set

    /** L'écran s'abonne ici pour se rafraîchir. */
    val listeners = mutableSetOf<() -> Unit>()

    /** Le service de mot d'activation libère / reprend le micro grâce à ça. */
    private val LIVE = Regex("\\b(mode live|passe en live|passer en live|atlas live|lance le live|regarde (autour de moi|ce que je (te )?montre|avec la caméra))")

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
        spend = Spend(app)
        history = History(app)
        phoneTools = PhoneTools(app, prefs).apply { imageSink = { turnImages += it } }
        brain = AtlasBrain(
            apiKey = { prefs.apiKey },
            tools = phoneTools.all(),
            systemPrompt = ::systemPrompt,
            model = { claudeModel() },
            onCost = { m, usd, first -> spend.add(m, usd, first) },
        )
        // On reprend la dernière conversation si elle date de moins de 6 heures
        val last = runCatching { history.list().firstOrNull() }.getOrNull()
        if (last != null && System.currentTimeMillis() - last.updated < 6 * 3600_000L) open(last.id)
        else currentId = history.newId()
        sync = Sync(prefs, history, phoneTools, spend)
        runCatching { GarminBridge.start(app) }
        syncNow()
        CrashLog.take(app)?.let { report ->
            crashReport = report
            val firstLines = report.lines().filter { it.isNotBlank() }.take(4).joinToString("\n")
            entries += Entry(fromUser = false, error = true,
                text = "Atlas s'est fermé la dernière fois à cause d'une erreur. Si ça se reproduit, " +
                    "fais un appui long sur ce message pour copier le rapport et l'envoyer.\n\n$firstLines")
        }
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
            append(prefs.profileBlock().trimStart('\n')).append("\n")
            append("Mémorise avec remember les informations durables importantes (prénom, proches, préférences).\n")
            append("Date et heure : $now.")
            if (memory.isNotEmpty()) append("\n\nCe que tu sais sur l'utilisateur :\n- ").append(memory.joinToString("\n- "))
        }
    }

    private fun notifyUi() = listeners.toList().forEach { it() }

    /** Enregistre la conversation en cours (en arrière-plan). */
    private fun persist() {
        val id = currentId
        val snapshot = entries.toList()
        io.execute {
            runCatching { history.save(id, snapshot) }
            runCatching { AtlasWidgets.onConversation(app, snapshot, id) }   // widget « Dernière réponse »
        }
    }

    /** Rouvre une conversation de l'historique ; Atlas se souvient de ce qui s'y est dit. */
    fun open(id: String) {
        if (state == State.THINKING) return
        val loaded = history.load(id)
        entries.clear(); entries += loaded
        currentId = id
        awaitingYesNo = null
        brain.restore(loaded.filter { !it.error }.map { it.fromUser to it.text })
        notifyUi()
    }

    /** Renomme une conversation (le PC reçoit le nouveau nom à la synchronisation). */
    fun renameConversation(id: String, title: String) {
        val t = title.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ").take(80)
        if (t.isEmpty()) return
        history.rename(id, t)
        syncNow()
    }

    fun deleteConversation(id: String) {
        history.delete(id)
        prefs.deletedIds = prefs.deletedIds + (id to System.currentTimeMillis())   // le PC la supprimera aussi
        if (id == currentId) reset()
        syncNow()
    }

    /** Synchronise l'historique et la mémoire avec le PC (en arrière-plan, sans bloquer). */
    fun syncNow() {
        if (!::sync.isInitialized || syncQueued) return
        syncQueued = true
        syncer.execute {
            syncQueued = false
            runCatching { io.submit {}.get() }          // on attend que la conversation soit enregistrée
            val r = runCatching { sync.run() }.getOrNull() ?: return@execute
            if (r.any) main.post { applySync(r) }
        }
    }

    private fun applySync(r: Sync.Result) {
        syncVersion++
        if (state == State.IDLE) {
            if (currentId in r.deleted) { reset(); return }
            if (currentId in r.changed) {
                val loaded = history.load(currentId)
                entries.clear(); entries += loaded
                convVersion++
                runCatching { brain.restore(loaded.filter { !it.error }.map { it.fromUser to it.text }) }
            }
        }
        notifyUi()
    }

    private fun setState(s: State) {
        state = s; notifyUi()
        // « Je t'écoute… » sur les widgets (en économie de batterie : seulement au retour au repos)
        if (s == State.IDLE || !Battery.saving(app)) io.execute { runCatching { AtlasWidgets.refreshAll(app) } }
    }

    // ===================================================================== //
    //  Entrées
    // ===================================================================== //

    /** Commande tapée au clavier : réponse affichée (et lue si demandé). */
    /** Renvoie false si le message n'a pas pu partir (Atlas est déjà en train de répondre). */
    fun send(text: String, viaVoice: Boolean = false, files: List<Picked> = emptyList()): Boolean {
        val t = text.trim()
        if ((t.isEmpty() && files.isEmpty()) || state == State.THINKING) return false
        if (files.isEmpty() && LIVE.containsMatchIn(t.lowercase(Locale.FRANCE))) {
            // « Passe en live », « mode live », « regarde autour de moi »… : on ouvre Atlas Live
            stopAll()
            app.startActivity(Intent(app, LiveActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return true
        }
        voiceMode = viaVoice
        val others = files.filter { !it.isImage }.joinToString("\n") { "Pièce jointe : ${it.name}" }
        entries += Entry(fromUser = true, text = listOf(t, others).filter { it.isNotBlank() }.joinToString("\n"),
            images = files.filter { it.isImage }.map { it.path })
        setState(State.THINKING)
        persist()
        turnImages.clear()
        val earlier = entries.dropLast(1).filter { !it.error && it.confirmId == null }.map { it.fromUser to it.text }
        worker.execute {
            val choice = prefs.aiModel
            val pcOnly = choice == "local" || choice == "mistral"
            // Modèle gratuit du PC choisi, ou mode auto avec une question simple : on demande au PC.
            // Les demandes qui agissent sur le téléphone et les pièces jointes restent pour Claude.
            val askPc = if (pcOnly) files.isEmpty() && !Routing.needsPhone(t)
                        else choice == "auto" && prefs.freeFirst && Routing.freeCanAnswer(t, files.isNotEmpty())
            var note: String? = null
            if (askPc) {
                val free = runCatching { phoneTools.askPcFree(t, earlier, viaVoice, if (pcOnly) choice else "auto") }.getOrNull()
                if (free != null) {
                    syncBrain(free.text)
                    val label = if (free.engine == "claude") "Claude (via le PC)" else "Gratuit · ${engineName(free.engine)} (PC)"
                    main.post { handleReply(Reply(free.text, listOf(label))) }
                    return@execute
                }
                if (pcOnly) note = "${modelName(choice)} indisponible (PC injoignable) : réponse de Claude"
            } else if (pcOnly) {
                note = if (files.isNotEmpty()) "Pièce jointe : réponse de Claude" else "Action sur le téléphone : réponse de Claude"
            }
            val attachments = runCatching { files.map { Attachments.toAttachment(it) } }.getOrDefault(emptyList())
            var reply = try {
                brain.ask(t, attachments)
            } catch (e: Throwable) {
                Reply("Oups, une erreur inattendue : ${e.javaClass.simpleName}", error = true)
            }
            if (reply.error && reply.confirmId == null) reply = backup(t, attachments, reply)
            else if (!reply.error && claudeModel().contains("haiku")) reply = reply.copy(actions = reply.actions + "Claude Haiku 5.5")
            else if (!reply.error && claudeModel().contains("fable")) reply = reply.copy(actions = reply.actions + "Claude Fable 5.2")
            note?.let { n -> reply = reply.copy(actions = listOf(n) + reply.actions) }
            main.post { handleReply(reply) }
        }
        return true
    }

    /**
     * Claude n'a pas répondu (plus de crédit, panne, pas de clé...) : on essaie les cerveaux
     * de secours gratuits, dans l'ordre : Mistral, puis Atlas sur le PC (qui a Ollama).
     */
    private fun backup(text: String, attachments: List<atlas.core.Attachment>, failed: Reply): Reply {
        val problems = mutableListOf<String>()
        val turns = entries.filter { !it.error && it.confirmId == null }.map { it.fromUser to it.text }
        if (prefs.mistralKey.isNotBlank()) {
            try {
                val answer = MistralFallback.ask(prefs.mistralKey, systemPrompt(), turns, attachments)
                syncBrain(answer)
                return Reply(answer, listOf("Réponse de Mistral (Claude indisponible)"))
            } catch (e: MistralFallback.Failure) {
                problems += "Mistral : ${e.message}"
            } catch (e: Exception) {
                problems += "Mistral : ${e.javaClass.simpleName}"
            }
        }
        if (prefs.pcUrl.isNotBlank()) {
            val answer = runCatching { phoneTools.askPcAsBackup(text) }.getOrNull()
            if (answer != null) {
                syncBrain(answer)
                return Reply(answer, listOf("Réponse d'Atlas sur le PC (Claude indisponible)"))
            }
            problems += "PC : pas de réponse"
        }
        if (problems.isEmpty()) return failed
        return failed.copy(text = failed.text + "\n\nSecours essayés : " + problems.joinToString(" ; "))
    }

    /** Modèles proposés dans l'appli (identifiant enregistré -> nom affiché). */
    fun claudeModelFor(choice: String) = when (choice) {
        "opus" -> "claude-opus-5-5"
        "fable" -> "claude-fable-5-2"
        else -> "claude-haiku-5-5"
    }

    val MODELS = linkedMapOf(
        "auto" to "Auto",
        "opus" to "Claude Opus 5.5",
        "haiku" to "Claude Haiku 5.5",
        "local" to "Qwen 2.5 (PC)",
        "mistral" to "Mistral (PC)",
        "fable" to "Claude Fable 5.2",
    )
    fun modelName(id: String = prefs.aiModel) = MODELS[id] ?: "Auto"

    /** Modèle Claude utilisé sur le téléphone selon le choix fait dans l'appli. */
    // Le Claude de base est Haiku (Auto, Haiku, et secours des modèles du PC).
    // Opus et Fable (plus intelligents, plus chers) seulement quand on les choisit soi-même.
    fun claudeModel() = claudeModelFor(prefs.aiModel)

    private fun engineName(e: String) = when (e) { "local" -> "qwen2.5"; "mistral" -> "Mistral"; else -> e }

    /** La dernière réponse vient d'un modèle gratuit : on peut la refaire avec Claude. */
    fun canAskClaude(): Boolean = state != State.THINKING &&
        entries.lastOrNull()?.let { !it.fromUser && it.actions.any { a -> a.startsWith("Gratuit") } } == true

    /** « Demander à Claude » : refait la dernière réponse avec Claude, sur le téléphone. */
    fun askClaudeAgain() {
        if (!canAskClaude()) return
        entries.removeAt(entries.lastIndex)
        val question = entries.lastOrNull { it.fromUser }?.text ?: return
        val before = entries.dropLast(1).filter { !it.error && it.confirmId == null }.map { it.fromUser to it.text }
        setState(State.THINKING)
        persist()
        worker.execute {
            runCatching { brain.restore(before) }
            val reply = try { brain.ask(question) } catch (e: Throwable) {
                Reply("Oups, une erreur inattendue : ${e.javaClass.simpleName}", error = true)
            }
            main.post { handleReply(reply) }
        }
    }

    /** Claude retrouvera la réponse du secours dans la conversation quand il reviendra. */
    private fun syncBrain(answer: String) {
        val turns = entries.filter { !it.error && it.confirmId == null }.map { it.fromUser to it.text } + (false to answer)
        runCatching { brain.restore(turns) }
    }

    fun confirm(entry: Entry, approved: Boolean) {
        val id = entry.confirmId ?: return
        entry.answered = true
        awaitingYesNo = null
        setState(State.THINKING)
        worker.execute {
            val reply = try { brain.confirm(id, approved) } catch (e: Throwable) {
                Reply("Oups, une erreur inattendue : ${e.javaClass.simpleName}", error = true)
            }
            main.post { handleReply(reply) }
        }
    }

    /** Nouvelle conversation (l'ancienne reste dans l'historique). */
    fun reset() {
        if (state == State.THINKING) return
        brain.reset(); entries.clear(); awaitingYesNo = null
        currentId = history.newId()
        notifyUi()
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
            try {
                recognizer?.destroy()
                recognizer = SpeechRecognizer.createSpeechRecognizer(app, comp).apply {
                    setRecognitionListener(listener)
                    startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "fr-FR")
                        .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true))
                }
                setState(State.LISTENING)
            } catch (e: Exception) {
                recognizer = null
                addAtlas("Le micro n'a pas pu démarrer (${e.javaClass.simpleName}). Réessaie.", error = true)
                endVoiceTurn()
            }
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
            // Erreurs sans gravité (rien entendu, service coupé ou occupé) : on s'arrête sans rien afficher
            val quiet = setOf(
                SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT,
                SpeechRecognizer.ERROR_CLIENT, SpeechRecognizer.ERROR_RECOGNIZER_BUSY,
                11, // ERROR_SERVER_DISCONNECTED
            )
            if (error !in quiet) {
                val why = when (error) {
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT, SpeechRecognizer.ERROR_SERVER ->
                        "Je n'ai pas pu comprendre : problème de connexion avec la reconnaissance vocale de Google."
                    SpeechRecognizer.ERROR_AUDIO -> "Le micro n'a pas fonctionné. Réessaie."
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Atlas n'a pas l'autorisation d'utiliser le micro."
                    else -> "Je n'ai pas pu écouter (erreur $error). Réessaie."
                }
                addAtlas(why, error = true)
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

    /** Réponse attendue par la montre Garmin (question posée depuis la montre). */
    var watchReply: ((Reply) -> Unit)? = null

    private fun handleReply(r: Reply) {
        watchReply?.let { cb -> watchReply = null; runCatching { cb(r) } }
        val images = turnImages.toList().also { turnImages.clear() }
        entries += Entry(fromUser = false, text = r.text, actions = r.actions, confirmId = r.confirmId,
            error = r.error, images = images)
        persist()
        syncNow()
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
        entries += Entry(fromUser = false, text = text, error = error); notifyUi(); persist()
    }

    private fun speak(text: String, then: () -> Unit) {
        afterSpeech = then
        setState(State.SPEAKING)
        val r = try {
            tts.speak(text.take(3900), TextToSpeech.QUEUE_FLUSH, null, "atlas-" + System.nanoTime())
        } catch (e: Exception) { TextToSpeech.ERROR }
        if (r != TextToSpeech.SUCCESS) speechFinished()
    }

    private fun speechFinished() {
        val next = afterSpeech
        afterSpeech = null
        next?.invoke() ?: endVoiceTurn()
    }

    private fun endVoiceTurn() {
        runCatching { recognizer?.destroy() }; recognizer = null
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
