package com.aman.personalagent.ai

/** Pure policy for foreground-only, explicitly requested speech. */
internal object VoiceSafety {
    fun mayInteract(foreground: Boolean, focused: Boolean, stopped: Boolean): Boolean =
        foreground && focused && !stopped

    fun mayUseAudio(foreground: Boolean, focused: Boolean, stopped: Boolean, muted: Boolean): Boolean =
        mayInteract(foreground, focused, stopped) && !muted
}

/** Provider activity is a request state, not proof that the device is recording audio. */
enum class VoicePhase { IDLE, LISTEN_REQUESTED, SPEECH_PREPARING, SPEAKING, CLOSED }

/** Main-thread-only generation gate. Late provider completions cannot resume a cancelled request. */
internal class SpeechRequestEpoch {
    private var generation = 0L
    private var active = false

    fun begin(): Long {
        generation++
        active = true
        return generation
    }

    fun isCurrent(request: Long): Boolean = active && generation == request

    fun invalidate() {
        active = false
    }
}
