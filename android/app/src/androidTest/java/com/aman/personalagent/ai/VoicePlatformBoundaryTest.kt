package com.aman.personalagent.ai

import android.content.Intent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.aman.personalagent.calls.CallBridge
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.atomic.AtomicBoolean

/** Runs on a device without recording speech, opening a dialer or placing a call. */
@RunWith(AndroidJUnit4::class)
class VoicePlatformBoundaryTest {
    @Test fun closedVoiceRefusesRecognitionAndOutput() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val spoken = AtomicBoolean(true)
        instrumentation.runOnMainSync {
            val voice = OfflineVoice(instrumentation.targetContext)
            voice.close()
            var refused = false
            assertFalse(voice.listen(onText = { fail("Cancelled voice delivered text") },
                onError = { refused = true }))
            assertTrue(refused)
            voice.speak("Synthetic fixture", ReplyLanguage.ENGLISH) { spoken.set(it) }
        }
        instrumentation.waitForIdleSync()
        assertFalse(spoken.get())
    }

    @Test fun finishInputNeverStartsOrRevivesMutedOrClosedVoice() {
        val instrumentation=InstrumentationRegistry.getInstrumentation()
        instrumentation.runOnMainSync {
            val phases=mutableListOf<VoicePhase>()
            val voice=OfflineVoice(instrumentation.targetContext,foregroundConsent={false},onPhase={phases.add(it)})
            assertFalse(voice.finishInput())
            assertFalse(voice.listen(onText={fail("Muted recognition should not start")},onError={}))
            assertFalse(voice.finishInput())
            voice.close()
            assertFalse(voice.finishInput())
            assertEquals(listOf(VoicePhase.CLOSED),phases)
        }
    }

    @Test fun dialerIntentNeverPlacesCall() {
        val number = "+919876543210"
        val intent = CallBridge.dialerIntent(number)
        assertEquals(Intent.ACTION_DIAL, intent.action)
        assertEquals("tel", intent.data?.scheme)
        assertEquals(number, intent.data?.schemeSpecificPart)
        assertTrue(runCatching { CallBridge.dialerIntent("*123#") }.isFailure)
    }
}
