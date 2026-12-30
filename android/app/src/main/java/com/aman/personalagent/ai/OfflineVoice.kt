package com.aman.personalagent.ai

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.media.AudioManager
import android.media.AudioFocusRequest
import android.media.AudioAttributes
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
class OfflineVoice(
    context: Context,
    private val foregroundConsent: () -> Boolean = { false },
    private val onPhase: (VoicePhase) -> Unit = {}
) : AutoCloseable {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var recognitionTimeout: Runnable? = null
    private var audioWatchdog: Runnable? = null
    private val inputTurn=InputTurn()
    private var speechTimeout: Runnable? = null
    private val audioManager=app.getSystemService(AudioManager::class.java)
    private var focusRequest: AudioFocusRequest?=null
    private var tts: TextToSpeech? = null
    private var pendingTts: ((Boolean) -> Unit)? = null
    private var ready = false
    private val speechEpoch = SpeechRequestEpoch()
    private var closed = false
    private fun allowed(): Boolean = !closed && runCatching {
        foregroundConsent() && audioManager?.mode == AudioManager.MODE_NORMAL
    }.getOrDefault(false)
    private fun phase(value: VoicePhase) { onPhase(value) }
    private fun microphoneGranted(): Boolean =
        app.checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED

    // Focus, call mode, and permission can change while a provider is active,
    // without another Activity lifecycle event. Fail closed rather than wait for
    // the full turn deadline. This does not request access to call audio.
    private fun watchAudio() {
        audioWatchdog?.let(main::removeCallbacks)
        val watcher=object: Runnable {
            override fun run() {
                if(closed || audioWatchdog!==this) return
                if(!allowed() || (recognizer!=null && !microphoneGranted())) {
                    release()
                    return
                }
                if(recognizer!=null || pendingTts!=null) main.postDelayed(this,200L)
                else audioWatchdog=null
            }
        }
        audioWatchdog=watcher
        main.post(watcher)
    }
    private fun stopWatchdogIfIdle() {
        if(recognizer==null && pendingTts==null) {
            audioWatchdog?.let(main::removeCallbacks)
            audioWatchdog=null
        }
    }

    /** User tap only; final recognition may arrive, but no new recognition starts. */
    fun finishInput(): Boolean {
        if(Looper.myLooper()!=Looper.getMainLooper() || closed) return false
        val engine=recognizer ?: return false
        if(!allowed() || !microphoneGranted()) { release();return false }
        if(!inputTurn.end()) return false
        phase(inputTurn.phase)
        return try { engine.stopListening(); true }
        catch (_: Exception) { stopListening(); false }
    }

    fun isRecognitionAvailable(): Boolean =
        Build.VERSION.SDK_INT >= 31 &&
            runCatching { SpeechRecognizer.isOnDeviceRecognitionAvailable(app) }.getOrDefault(false)

    fun listen(
        onText: (String) -> Unit,
        onError: (String) -> Unit,
        language: ReplyLanguage = ReplyLanguage.HINGLISH
    ): Boolean {
        if (Looper.myLooper() != Looper.getMainLooper() || !allowed()) {
            onError("Voice is muted, stopped or not in the foreground.")
            return false
        }
        if (Build.VERSION.SDK_INT < 31 || !isRecognitionAvailable()) {
            onError("On-device speech recognition is unavailable.")
            return false
        }
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            onError("Microphone permission is required for a user-started voice command.")
            return false
        }
        if (pendingTts != null) {
            onError("Cancel speech output before starting recognition.")
            return false
        }
        if (recognizer != null) {
            onError("A voice command is already active. Cancel it first.")
            return false
        }
        return try {
            val engine = SpeechRecognizer.createOnDeviceSpeechRecognizer(app)
            recognizer = engine
            check(inputTurn.start())
            engine.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    if(recognizer===engine && allowed() && microphoneGranted()) { inputTurn.ready();phase(inputTurn.phase) }
                }
                override fun onBeginningOfSpeech() {
                    if(recognizer===engine && allowed() && microphoneGranted()) { inputTurn.speech();phase(inputTurn.phase) }
                }
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {
                    if(recognizer===engine && allowed() && microphoneGranted() && inputTurn.end()) phase(inputTurn.phase)
                }
                override fun onPartialResults(partialResults: Bundle?) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
                override fun onError(error: Int) {
                    if (recognizer === engine) {
                        val permitted = allowed() && microphoneGranted()
                        if(permitted) {
                            stopListening()
                            onError("On-device recognition failed (code $error). No online fallback used.")
                        } else release()
                    }
                }
                override fun onResults(results: Bundle?) {
                    if (recognizer !== engine) return
                    if (!allowed() || !microphoneGranted()) { release(); return }
                    val result = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                    stopListening()
                    if (result.isNullOrBlank() || result.length > 500 || DraftAssistant.isSensitive(result)) {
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
            recognitionTimeout = Runnable {
                if (recognizer === engine) {
                    val permitted=allowed() && microphoneGranted()
                    if(permitted) { stopListening();onError("Voice command timed out; microphone released.") }
                    else release()
                }
            }.also { main.postDelayed(it, 15_000L) }
            if(!allowed()) { stopListening(); return false }
            phase(inputTurn.phase)
            watchAudio()
            engine.startListening(intent)
            true
        } catch (_: Exception) {
            stopListening()
            onError("Unable to start on-device recognition.")
            false
        }
    }

    private fun stopListening() {
        recognitionTimeout?.let { main.removeCallbacks(it) }
        recognitionTimeout = null
        val engine = recognizer
        recognizer = null
        inputTurn.reset()
        stopWatchdogIfIdle()
        runCatching { engine?.cancel() }
        runCatching { engine?.destroy() }
        if(!closed && pendingTts==null) phase(VoicePhase.IDLE)
    }

    fun speak(text: String, language: ReplyLanguage, onResult: (Boolean) -> Unit) {
        main.post {
            if (!allowed() || recognizer != null || text.length > 500 || text.isBlank() || DraftAssistant.isSensitive(text)) {
                onResult(false)
                return@post
            }
            if (pendingTts != null) {
                onResult(false)
                return@post
            }
            pendingTts = onResult
            watchAudio()
            phase(VoicePhase.SPEECH_PREPARING)
            val request = speechEpoch.begin()
            speechTimeout = Runnable {
                if (!closed && speechEpoch.isCurrent(request) && pendingTts != null) {
                    runCatching { tts?.stop() }
                    // If init was stuck, discard the engine; its delayed init callback
                    // must not be allowed to satisfy a later speech request.
                    if (!ready) {
                        runCatching { tts?.shutdown() }
                        tts = null
                    }
                    finishTts(false)
                }
            }.also { main.postDelayed(it, 15_000L) }
            if (tts != null && ready) {
                speakReady(text, language, request)
                return@post
            }
            if (tts != null) {
                // Initialization already underway; refuse rather than speak stale text.
                finishTts(false)
                return@post
            }
            try {
                tts = TextToSpeech(app) { status ->
                    main.post init@ {
                        if (speechEpoch.isCurrent(request) && pendingTts != null) {
                            if(!allowed()) { release(); return@init }
                            ready = status == TextToSpeech.SUCCESS
                            if (ready) speakReady(text, language, request) else {
                                runCatching { tts?.shutdown() }
                                tts = null
                                finishTts(false)
                            }
                        }
                    }
                }
            } catch (_: Exception) {
                tts = null
                ready = false
                finishTts(false)
            }
        }
    }

    private fun speakReady(text: String, language: ReplyLanguage, request: Long) {
        if(!allowed() || !speechEpoch.isCurrent(request)) { release();return }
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
            engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {
                    if (utteranceId==id) main.post {
                        if(speechEpoch.isCurrent(request)) {
                            if(allowed()) phase(VoicePhase.SPEAKING) else release()
                        }
                    }
                }
                override fun onDone(utteranceId: String?) {
                    if (utteranceId == id) main.post { if (speechEpoch.isCurrent(request)) { if(allowed()) finishTts(true) else release() } }
                }
                @Deprecated("Android legacy callback")
                override fun onError(utteranceId: String?) {
                    if (utteranceId == id) main.post { if (speechEpoch.isCurrent(request)) { if(allowed()) finishTts(false) else release() } }
                }
            })
            if(!allowed()) { release();return }
            val attributes=AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
            if(engine.setAudioAttributes(attributes)!=TextToSpeech.SUCCESS) { finishTts(false);return }
            val focus=AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(attributes)
                .setWillPauseWhenDucked(true)
                .setOnAudioFocusChangeListener({ change ->
                    if(change!=AudioManager.AUDIOFOCUS_GAIN && speechEpoch.isCurrent(request)) release()
                },main).build()
            if(audioManager?.requestAudioFocus(focus)!=AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
                finishTts(false);return
            }
            focusRequest=focus
            if(!allowed()) { release();return }
            if (engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id) != TextToSpeech.SUCCESS) finishTts(false)
        } catch (_: Exception) {
            finishTts(false)
        }
    }

    private fun abandonFocus() {
        val focus=focusRequest
        focusRequest=null
        if(focus!=null) runCatching { audioManager?.abandonAudioFocusRequest(focus) }
    }

    private fun finishTts(success: Boolean) {
        abandonFocus()
        speechTimeout?.let { main.removeCallbacks(it) }
        speechTimeout = null
        speechEpoch.invalidate()
        val callback = pendingTts
        pendingTts = null
        stopWatchdogIfIdle()
        if(!closed) phase(VoicePhase.IDLE)
        if(allowed()) callback?.invoke(success)
    }

    private fun release() {
        if (closed) return
        closed = true
        speechEpoch.invalidate()
        stopListening()
        speechTimeout?.let { main.removeCallbacks(it) }
        speechTimeout = null
        // Never invoke a stale UI completion on cancellation/foreground loss/STOP.
        pendingTts = null
        stopWatchdogIfIdle()
        abandonFocus()
        runCatching { tts?.stop() }
        runCatching { tts?.shutdown() }
        tts = null
        ready = false
        phase(VoicePhase.CLOSED)
    }

    override fun close() {
        if (Looper.myLooper() == Looper.getMainLooper()) release()
        else main.post { release() }
    }
}
