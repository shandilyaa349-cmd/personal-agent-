package com.aman.personalagent.ai

/** Pure policy for foreground-only, explicitly requested speech. */
internal object VoiceSafety {
    fun mayInteract(foreground: Boolean, focused: Boolean, stopped: Boolean): Boolean =
        foreground && focused && !stopped

    fun mayUseAudio(foreground: Boolean, focused: Boolean, stopped: Boolean, muted: Boolean): Boolean =
        mayInteract(foreground, focused, stopped) && !muted
}

/** Provider activity is a request state, not proof that the device is recording audio. */
enum class VoicePhase { IDLE, LISTEN_REQUESTED, LISTEN_READY, SPEECH_DETECTED, RESULT_PENDING, SPEECH_PREPARING, SPEAKING, CLOSED }

/** One half-duplex, explicit recognition turn. Finish requests a result, never starts audio. */
internal class InputTurn {
    var phase=VoicePhase.IDLE
        private set
    fun start(): Boolean {
        if(phase!=VoicePhase.IDLE) return false
        phase=VoicePhase.LISTEN_REQUESTED
        return true
    }
    fun ready() {
        if(phase==VoicePhase.LISTEN_REQUESTED) phase=VoicePhase.LISTEN_READY
    }
    fun speech() {
        if(phase in setOf(VoicePhase.LISTEN_REQUESTED,VoicePhase.LISTEN_READY)) phase=VoicePhase.SPEECH_DETECTED
    }
    fun end(): Boolean {
        if(!canFinish(phase)) return false
        phase=VoicePhase.RESULT_PENDING
        return true
    }
    fun reset() { phase=VoicePhase.IDLE }
    companion object {
        fun canFinish(phase: VoicePhase): Boolean = phase in setOf(VoicePhase.LISTEN_REQUESTED,VoicePhase.LISTEN_READY,VoicePhase.SPEECH_DETECTED)
    }
}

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
