package com.atlas.assistant

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.garmin.android.connectiq.ConnectIQ
import com.garmin.android.connectiq.IQApp
import com.garmin.android.connectiq.IQDevice

/**
 * Pont avec l'appli Atlas de la montre Garmin (dossier garmin/ du projet).
 * La montre envoie {"q": "question"} ; le téléphone répond {"a": "réponse"}.
 * Les messages passent par l'appli Garmin Connect (Bluetooth), sans internet côté montre.
 * La question suit le même chemin que dans l'appli : gratuit sur le PC d'abord, sinon Haiku.
 */
object GarminBridge {
    /** Même identifiant que dans garmin/manifest.xml. */
    const val WATCH_APP_ID = "8b3f6a2e1c4d4e7fa9b05d2c6e8f1a43"
    private const val MAX_CHARS = 1500           // la montre a peu de mémoire
    private const val TAG = "AtlasGarmin"

    private val main = Handler(Looper.getMainLooper())
    private var ciq: ConnectIQ? = null
    private val app = IQApp(WATCH_APP_ID)
    private val registered = mutableSetOf<Long>()

    val presets = listOf("Quelle heure est-il ?", "Quel temps fait-il ?", "Mon agenda aujourd'hui",
        "Mes derniers mails", "Lance ma musique", "Raconte-moi une blague")

    fun start(context: Context) {
        if (ciq != null) return
        val c = ConnectIQ.getInstance(context.applicationContext, ConnectIQ.IQConnectType.WIRELESS)
        ciq = c
        c.initialize(context.applicationContext, false, object : ConnectIQ.ConnectIQListener {
            override fun onSdkReady() { registerDevices() }
            override fun onInitializeError(status: ConnectIQ.IQSdkErrorStatus?) {
                Log.i(TAG, "Garmin Connect indisponible : $status"); ciq = null
            }
            override fun onSdkShutDown() { registered.clear() }
        })
    }

    private fun registerDevices() {
        val c = ciq ?: return
        val devices = runCatching { c.knownDevices }.getOrNull() ?: return
        for (d in devices) {
            if (!registered.add(d.deviceIdentifier)) continue
            runCatching {
                c.registerForEvents(d, { dev, status ->
                    if (status == IQDevice.IQDeviceStatus.CONNECTED) registered.add(dev.deviceIdentifier)
                }, app) { dev, _, messages, status ->
                    if (status == ConnectIQ.IQMessageStatus.SUCCESS) messages.forEach { onMessage(dev, it) }
                }
            }.onFailure { Log.i(TAG, "Montre ${d.friendlyName} : ${it.message}"); registered.remove(d.deviceIdentifier) }
        }
    }

    private fun onMessage(device: IQDevice, msg: Any?) {
        val map = msg as? Map<*, *> ?: return
        if (map["hello"] != null) { send(device, mapOf("presets" to presets)); return }
        val q = (map["q"] as? String)?.trim().orEmpty()
        if (q.isEmpty()) return
        main.post {
            if (AtlasSession.watchReply != null || AtlasSession.state == State.THINKING) {
                send(device, mapOf("a" to "Atlas répond déjà à une autre question. Réessaie dans un instant."))
                return@post
            }
            AtlasSession.watchReply = { r ->
                val text = when {
                    r.confirmId != null -> "Confirme sur ton téléphone : ${r.text}"
                    else -> r.text
                }
                send(device, mapOf("a" to clean(text)))
            }
            if (!AtlasSession.send(q)) {
                AtlasSession.watchReply = null
                send(device, mapOf("a" to "Atlas n'a pas pu recevoir la question."))
            }
        }
    }

    /** Texte simple pour la petite police de la montre (sans markdown ni emojis). */
    private fun clean(t: String): String {
        var s = t.replace(Regex("```[\\s\\S]*?```"), "[code]")
            .replace(Regex("[*_#`>]"), "")
            .replace(Regex("\\[([^\\]]+)]\\([^)]+\\)"), "$1")
            .replace(Regex("[\\x{1F000}-\\x{1FAFF}\\x{2600}-\\x{27BF}\\x{FE0F}]"), "")
            .replace(Regex("\n{3,}"), "\n\n").trim()
        if (s.length > MAX_CHARS) s = s.take(MAX_CHARS).substringBeforeLast(' ') + "… (suite sur le téléphone)"
        return s.ifEmpty { "C'est fait." }
    }

    private fun send(device: IQDevice, payload: Any) {
        runCatching { ciq?.sendMessage(device, app, payload) { _, _, status -> Log.i(TAG, "Envoi montre : $status") } }
    }
}
