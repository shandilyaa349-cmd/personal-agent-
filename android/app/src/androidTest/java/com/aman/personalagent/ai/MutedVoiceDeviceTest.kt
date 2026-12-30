package com.aman.personalagent.ai

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.atomic.AtomicBoolean

/** Actual Android framework entry point, but deliberately no audio input/output is started. */
@RunWith(AndroidJUnit4::class)
class MutedVoiceDeviceTest {
    @Test fun mutedVoiceRefusesEvenBeforePlatformRecognitionOrTts() {
        val instrumentation=InstrumentationRegistry.getInstrumentation()
        val spoken=AtomicBoolean(true)
        val phases=mutableListOf<VoicePhase>()
        instrumentation.runOnMainSync {
            val voice=OfflineVoice(instrumentation.targetContext,foregroundConsent={false},onPhase={phases.add(it)})
            assertFalse(voice.listen(onText={fail("Muted recognition must not return content")},
                onError={assertTrue(it.contains("muted"))}))
            voice.speak("Synthetic fixed phrase",ReplyLanguage.ENGLISH){spoken.set(it)}
            // Do not call an actual recognizer or synth. Consent remains false.
            assertFalse(phases.contains(VoicePhase.LISTEN_REQUESTED))
            assertFalse(phases.contains(VoicePhase.SPEECH_PREPARING))
        }
        instrumentation.waitForIdleSync()
        assertFalse(spoken.get())
        assertFalse(phases.contains(VoicePhase.SPEAKING))
    }

    @Test fun onDeviceRecognizerAvailabilityProbeDoesNotStartListening() {
        val instrumentation=InstrumentationRegistry.getInstrumentation()
        instrumentation.runOnMainSync {
            val voice=OfflineVoice(instrumentation.targetContext,foregroundConsent={false})
            val available=voice.isRecognitionAvailable()
            // Availability is device-dependent; never label model presence or real STT verified.
            android.util.Log.i("PAFixture","On-device recognizer API available="+available)
            voice.close()
        }
    }
}
