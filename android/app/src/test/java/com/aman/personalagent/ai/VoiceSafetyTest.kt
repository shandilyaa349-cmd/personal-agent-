package com.aman.personalagent.ai

import org.junit.Assert.*
import org.junit.Test

class VoiceSafetyTest {
    @Test fun onlyForegroundFocusedAndNotStopped() {
        for (foreground in listOf(true, false))
            for (focused in listOf(true, false))
                for (stopped in listOf(true, false))
                    assertEquals(foreground && focused && !stopped,
                        VoiceSafety.mayInteract(foreground, focused, stopped))
    }

    @Test fun boundedInputTurnFinishIsOneShotAndLateCallbacksCannotRestart() {
        val turn=InputTurn()
        assertFalse(turn.end())
        assertTrue(turn.start())
        assertFalse(turn.start())
        assertEquals(VoicePhase.LISTEN_REQUESTED,turn.phase)
        turn.ready()
        assertEquals(VoicePhase.LISTEN_READY,turn.phase)
        turn.speech()
        assertEquals(VoicePhase.SPEECH_DETECTED,turn.phase)
        assertTrue(turn.end())
        assertFalse(turn.end())
        turn.ready();turn.speech()
        assertEquals(VoicePhase.RESULT_PENDING,turn.phase)
        turn.reset()
        turn.ready();turn.speech()
        assertEquals(VoicePhase.IDLE,turn.phase)
        assertTrue(turn.start())
    }

    @Test fun reviewResponseIsFixedNonSensitiveAndNeverClaimsExecution() {
        for(language in ReplyLanguage.entries) {
            val supported=VoiceReview.reply(language,true)
            val unsupported=VoiceReview.reply(language,false)
            assertNotEquals(supported,unsupported)
            assertFalse(DraftAssistant.isSensitive(supported))
            assertFalse(DraftAssistant.isSensitive(unsupported))
            assertTrue(supported.length<=500)
        }
        assertTrue(VoiceReview.reply(ReplyLanguage.ENGLISH,true).contains("Nothing has run"))
    }

    @Test fun staleProviderCompletionCannotResumeCancelledRequest() {
        val epoch = SpeechRequestEpoch()
        val first = epoch.begin()
        assertTrue(epoch.isCurrent(first))
        epoch.invalidate()
        assertFalse(epoch.isCurrent(first))
        val second = epoch.begin()
        assertFalse(epoch.isCurrent(first))
        assertTrue(epoch.isCurrent(second))
        epoch.invalidate()
        assertFalse(epoch.isCurrent(second))
    }
}
