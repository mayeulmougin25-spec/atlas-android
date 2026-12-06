package com.atlas.assistant.assist

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.service.voice.VoiceInteractionService
import android.service.voice.VoiceInteractionSession
import android.service.voice.VoiceInteractionSessionService
import android.speech.RecognitionListener
import android.speech.RecognitionService
import android.speech.SpeechRecognizer
import com.atlas.assistant.AtlasSession
import com.atlas.assistant.MainActivity

/*
 * Ces trois classes permettent à Android de proposer Atlas comme
 * « Assistant numérique » à la place de Google Assistant.
 */

/** Service principal déclaré auprès d'Android (il n'a rien à faire lui-même). */
class AtlasVoiceInteractionService : VoiceInteractionService()

/** Crée une « session » à chaque appui long sur le bouton assistant. */
class AtlasSessionService : VoiceInteractionSessionService() {
    override fun onNewSession(args: Bundle?): VoiceInteractionSession = AtlasVoiceSession(this)
}

class AtlasVoiceSession(context: Context) : VoiceInteractionSession(context) {
    override fun onShow(args: Bundle?, showFlags: Int) {
        super.onShow(args, showFlags)
        val intent = Intent(context, MainActivity::class.java)
            .putExtra(MainActivity.EXTRA_LISTEN, true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        if (Build.VERSION.SDK_INT >= 29) startAssistantActivity(intent) else context.startActivity(intent)
        hide()
    }
}

/**
 * Quand Atlas est l'assistant par défaut, Android peut aussi l'utiliser pour
 * la dictée vocale des autres applis. On relaie simplement vers le service
 * de reconnaissance de Google pour que tout continue de marcher.
 */
class AtlasRecognitionService : RecognitionService() {
    private var delegate: SpeechRecognizer? = null

    override fun onStartListening(intent: Intent, callback: Callback) {
        val comp = AtlasSession.recognizerComponent(this)
        if (comp == null) {
            callback.error(SpeechRecognizer.ERROR_CLIENT); return
        }
        delegate?.destroy()
        delegate = SpeechRecognizer.createSpeechRecognizer(this, comp).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) = callback.readyForSpeech(params)
                override fun onBeginningOfSpeech() = callback.beginningOfSpeech()
                override fun onRmsChanged(rmsdB: Float) = callback.rmsChanged(rmsdB)
                override fun onBufferReceived(buffer: ByteArray?) = callback.bufferReceived(buffer)
                override fun onEndOfSpeech() = callback.endOfSpeech()
                override fun onError(error: Int) = callback.error(error)
                override fun onResults(results: Bundle?) = callback.results(results)
                override fun onPartialResults(partialResults: Bundle?) = callback.partialResults(partialResults)
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
            startListening(intent)
        }
    }

    override fun onStopListening(callback: Callback) {
        delegate?.stopListening()
    }

    override fun onCancel(callback: Callback) {
        delegate?.cancel()
    }

    override fun onDestroy() {
        delegate?.destroy(); delegate = null
        super.onDestroy()
    }
}
