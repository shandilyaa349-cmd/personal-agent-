package com.aman.personalagent.calls

import android.os.Build
import android.telecom.Call
import android.telecom.CallScreeningService
import android.telecom.Connection

/**
 * Requires explicit platform CALL_SCREENING role. Never blocks, silences, answers,
 * rejects, or alters a call. Reply to Telecom immediately, before touching any state.
 */
class PermittedCallScreeningService : CallScreeningService() {
    override fun onScreenCall(callDetails: Call.Details) {
        val direction = callDetails.callDirection
        if (direction == Call.Details.DIRECTION_INCOMING) {
            respondToCall(callDetails, CallResponse.Builder()
                .setDisallowCall(false)
                .setRejectCall(false)
                .setSilenceCall(false)
                .setSkipCallLog(false)
                .setSkipNotification(false)
                .build())
        }
        if (!CallBridge.isEnabled(this)) return

        val kind = when (direction) {
            Call.Details.DIRECTION_INCOMING -> CallKind.INCOMING_SCREENED
            Call.Details.DIRECTION_OUTGOING -> CallKind.OUTGOING_OBSERVED
            else -> return
        }
        val verification = if (kind == CallKind.INCOMING_SCREENED && Build.VERSION.SDK_INT >= 30) {
            when (callDetails.callerNumberVerificationStatus) {
                Connection.VERIFICATION_STATUS_FAILED -> CallVerification.FAILED
                Connection.VERIFICATION_STATUS_PASSED -> CallVerification.PASSED
                else -> CallVerification.NOT_VERIFIED
            }
        } else CallVerification.UNSUPPORTED

        CallBridge.observeScreened(this, CallEvent(kind, System.currentTimeMillis(), verification))
    }
}
