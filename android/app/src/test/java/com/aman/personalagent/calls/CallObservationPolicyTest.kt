package com.aman.personalagent.calls

import org.junit.Assert.*
import org.junit.Test

class CallObservationPolicyTest {
    @Test fun onlyNetworkFailureFlagsPossibleSpam() {
        assertTrue(CallEvent(CallKind.INCOMING_SCREENED, 1, CallVerification.FAILED).potentialSpam)
        assertFalse(CallEvent(CallKind.INCOMING_SCREENED, 1, CallVerification.PASSED).potentialSpam)
        assertFalse(CallEvent(CallKind.INCOMING_SCREENED, 1, CallVerification.NOT_VERIFIED).potentialSpam)
        assertFalse(CallEvent(CallKind.INCOMING_SCREENED, 1).potentialSpam)
        assertFalse(CallEvent(CallKind.OUTGOING_OBSERVED, 1, CallVerification.FAILED).potentialSpam)
        assertFalse(CallEvent(CallKind.MISSED_NOTIFICATION, 1, CallVerification.FAILED).potentialSpam)
    }

    @Test fun acceptsOnlyExplicitMissedCallCategoryFromPermittedSources() {
        assertTrue(CallObservationPolicy.acceptsMissedNotification("com.whatsapp", "missed_call", null, false))
        assertTrue(CallObservationPolicy.acceptsMissedNotification("com.whatsapp.w4b", "missed_call", null, false))
        assertTrue(CallObservationPolicy.acceptsMissedNotification("test.dialer", "missed_call", "test.dialer", false))
        assertFalse(CallObservationPolicy.acceptsMissedNotification("test.other", "missed_call", "test.dialer", false))
        assertFalse(CallObservationPolicy.acceptsMissedNotification("com.whatsapp", "call", null, false))
        assertFalse(CallObservationPolicy.acceptsMissedNotification("com.whatsapp", "missed_call", null, true))
        assertFalse(CallObservationPolicy.acceptsMissedNotification("com.whatsapp", null, null, false))
    }

    @Test fun boundedHistoryKeepsNewest() {
        val list = (1..105).fold(emptyList<CallEvent>()) { state, i ->
            CallObservationPolicy.append(state, CallEvent(CallKind.INCOMING_SCREENED, i.toLong()))
        }
        assertEquals(100, list.size)
        assertEquals(105L, list.first().atMillis)
        assertEquals(6L, list.last().atMillis)
    }
}
