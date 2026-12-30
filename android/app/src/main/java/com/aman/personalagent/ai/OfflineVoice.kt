package com.aman.personalagent.ai

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale
import java.util.UUID

/**
 * Explicit foreground-only recognition. Android 31+ on-device recognizer only.
 * Device/language model availability varies. No network recognizer fallback.
 * TTS selects only an installed offline voice and never speaks sensitive text.
 */
class OfflineVoice(context: Context) : AutoCloseable {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var pendingTts: ((Boolean) -> Unit)? = null
    private var ready = false
    private var speechGeneration = 0L
    private var closed = false

    fun isRecognitionAvailable(): Boolean =
        Build.VERSION.SDK_INT >= 31 &&
            runCatching { SpeechRecognizer.isOnDeviceRecognitionAvailable(app) }.getOrDefault(false)

    fun listen(
        onText: (String) -> Unit,
        onError: (String) -> Unit,
        language: ReplyLanguage = ReplyLanguage.HINGLISH
    ): Boolean {
        if (Looper.myLooper() != Looper.getMainLooper() || closed ||
            Build.VERSION.SDK_INT < 31 || !isRecognitionAvailable()) {
            onError("On-device speech recognition is unavailable.")
            return false
        }
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            onError("Microphone permission is required for a user-started voice command.")
            return false
        }
        stopListening()
        return try {
            val engine = SpeechRecognizer.createOnDeviceSpeechRecognizer(app)
            recognizer = engine
            engine.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onPartialResults(partialResults: Bundle?) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
                override fun onError(error: Int) {
                    if (!closed && recognizer === engine) {
                        stopListening()
                        onError("On-device recognition failed (code $error). No online fallback used.")
                    }
                }
                override fun onResults(results: Bundle?) {
                    if (closed || recognizer !== engine) return
                    val result = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                    stopListening()
                    if (result.isNullOrBlank() || DraftAssistant.isSensitive(result)) {
                        onError("No safe voice command was recognized.")
                    } else onText(result)
                }
            })
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (language == ReplyLanguage.ENGLISH) "en-IN" else "hi-IN")
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            }
            engine.startListening(intent)
            true
        } catch (_: Exception) {
            stopListening()
            onError("Unable to start on-device recognition.")
            false
        }
    }

    private fun stopListening() {
        val engine = recognizer
        recognizer = null
        runCatching { engine?.cancel() }
        runCatching { engine?.destroy() }
    }

    fun speak(text: String, language: ReplyLanguage, onResult: (Boolean) -> Unit) {
        main.post {
            if (closed || text.isBlank() || DraftAssistant.isSensitive(text)) {
                onResult(false)
                return@post
            }
            if (pendingTts != null) {
                onResult(false)
                return@post
            }
            pendingTts = onResult
            speechGeneration++
            if (tts != null && ready) {
                speakReady(text, language)
                return@post
            }
            if (tts != null) {
                // Initialization already underway; refuse rather than speak stale text.
                finishTts(false)
                return@post
            }
            tts = TextToSpeech(app) { status ->
                main.post {
                    if (!closed && pendingTts != null) {
                        ready = status == TextToSpeech.SUCCESS
                        if (ready) speakReady(text, language) else {
                            tts?.shutdown()
                            tts = null
                            finishTts(false)
                        }
                    }
                }
            }
        }
    }

    private fun speakReady(text: String, language: ReplyLanguage) {
        val engine = tts ?: return finishTts(false)
        val locale = if (language == ReplyLanguage.HINDI) Locale.forLanguageTag("hi-IN")
            else Locale.forLanguageTag("en-IN")
        try {
            engine.stop()
            val voices = engine.voices.orEmpty().filter {
                !it.isNetworkConnectionRequired && it.locale.language == locale.language &&
                    TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features
            }
            val voice = voices.firstOrNull { it.locale == locale } ?: voices.firstOrNull()
            if (voice == null || engine.setVoice(voice) != TextToSpeech.SUCCESS) return finishTts(false)
            val id = UUID.randomUUID().toString()
            val generation = speechGeneration
            engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {}
                override fun onDone(utteranceId: String?) {
                    if (utteranceId == id) main.post { if (generation == speechGeneration) finishTts(true) }
                }
                @Deprecated("Android legacy callback")
                override fun onError(utteranceId: String?) {
                    if (utteranceId == id) main.post { if (generation == speechGeneration) finishTts(false) }
                }
            })
            if (engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id) != TextToSpeech.SUCCESS) finishTts(false)
        } catch (_: Exception) {
            finishTts(false)
        }
    }

    private fun finishTts(success: Boolean) {
        val callback = pendingTts
        pendingTts = null
        callback?.invoke(success)
    }

    override fun close() {
        main.post {
            closed = true
            speechGeneration++
            stopListening()
            finishTts(false)
            tts?.stop()
            tts?.shutdown()
            tts = null
            ready = false
        }
    }
}
