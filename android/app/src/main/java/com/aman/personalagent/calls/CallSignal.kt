package com.aman.personalagent.calls

/** Observations, not a determination of caller identity or intent. */
enum class CallKind { INCOMING_SCREENED, OUTGOING_OBSERVED, MISSED_NOTIFICATION }
enum class CallVerification { FAILED, PASSED, NOT_VERIFIED, UNSUPPORTED }
data class CallEvent(
    val kind: CallKind,
    val atMillis: Long,
    val verification: CallVerification = CallVerification.UNSUPPORTED,
    val source: String = "Android Telecom",
) {
    val potentialSpam: Boolean
        get() = kind == CallKind.INCOMING_SCREENED && verification == CallVerification.FAILED

    val advisory: String
        get() = when {
            potentialSpam -> "Caller-number verification failed; possible spoofing. Not proven spam."
            kind == CallKind.MISSED_NOTIFICATION -> "App posted a missed-call notification; no call history or audio accessed."
            kind == CallKind.OUTGOING_OBSERVED -> "Outgoing call observed by Telecom; outcome unknown."
            verification == CallVerification.PASSED -> "Carrier verified number; caller intent remains unknown."
            else -> "No network verification result; spam status unknown."
        }
}

internal object CallObservationPolicy {
    const val MAX_EVENTS = 100
    const val MISSED_CATEGORY = "missed_call"
    private val whatsApp = setOf("com.whatsapp", "com.whatsapp.w4b")

    /** Do not infer a missed call from localized text, a generic call notification or a ringing event. */
    fun acceptsMissedNotification(
        packageName: String, category: String?, defaultDialer: String?, isGroupSummary: Boolean,
    ): Boolean =
        !isGroupSummary && category == MISSED_CATEGORY &&
            (packageName in whatsApp || packageName == defaultDialer)

    fun append(history: List<CallEvent>, event: CallEvent): List<CallEvent> =
        (listOf(event) + history).take(MAX_EVENTS)
}
