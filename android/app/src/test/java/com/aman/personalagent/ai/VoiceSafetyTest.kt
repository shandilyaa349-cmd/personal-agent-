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
