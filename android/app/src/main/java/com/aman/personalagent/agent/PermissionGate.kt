package com.aman.personalagent.agent

/** All permissions are explicit. A granted system permission is not feature consent. */
internal object PermissionGate {
    fun monitorAllowed(stopped: Boolean, systemGranted: Boolean, consent: Boolean): Boolean =
        !stopped && systemGranted && consent

    fun callObservationAllowed(stopped: Boolean, roleGranted: Boolean,
                               permittedNotificationRoute: Boolean, consent: Boolean): Boolean =
        !stopped && consent && (roleGranted || permittedNotificationRoute)

    fun reminderAllowed(stopped: Boolean, systemNotificationsEnabled: Boolean): Boolean =
        !stopped && systemNotificationsEnabled

    // Permission callback informs only. The owner must explicitly press the action again.
    fun microphoneNotice(granted: Boolean): String = if (granted)
        "Microphone permission granted. Tap voice again to start one offline command."
    else "Microphone permission denied. No recording or speech recognition started."

    fun notificationNotice(granted: Boolean): String = if (granted)
        "Notification permission granted. Choose a reminder explicitly."
    else "Notification permission denied. Reminder notifications disabled."

    fun screeningNotice(granted: Boolean): String = if (granted)
        "Call-screening role granted. Observation still needs explicit consent."
    else "Call-screening role not granted. No Telecom call observation enabled."
}

/** Stops invalidate queued work even if the owner resumes before enqueue acknowledgement. */
internal class ConsentEpoch {
    private var generation=0L
    fun issue(): Long = generation
    fun invalidate() { generation++ }
    fun current(ticket: Long): Boolean = generation==ticket
}
