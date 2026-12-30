package com.aman.personalagent.calls

import android.app.Notification
import android.app.role.RoleManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.service.notification.StatusBarNotification
import android.telecom.TelecomManager
import com.aman.personalagent.agent.PermissionGate
import com.aman.personalagent.notifications.NotificationBridge
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Session-only metadata. Never reads notification extras, call log, contact list,
 * the actual phone number, or audio. No backup/export/network operation here.
 */
object CallBridge {
    private const val PREFS = "call_observation"
    private const val ENABLED = "enabled"
    private val lock = Any()
    private val _events = MutableStateFlow<List<CallEvent>>(emptyList())
    val events: StateFlow<List<CallEvent>> = _events.asStateFlow()
    // Only process-local identifiers for notification deduplication. Never persisted or logged.
    private val seen = LinkedHashSet<Int>()

    private fun stopped(context: Context) = context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false)
    fun routeAvailable(context: Context): Boolean = hasRole(context) || NotificationBridge.isEnabled(context)
    fun isEnabled(context: Context): Boolean = synchronized(lock) {
        PermissionGate.callObservationAllowed(stopped(context),hasRole(context),NotificationBridge.isEnabled(context),
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(ENABLED, false))
    }

    fun setEnabled(context: Context, enabled: Boolean): Boolean = synchronized(lock) {
        val actual=PermissionGate.callObservationAllowed(stopped(context),hasRole(context),NotificationBridge.isEnabled(context),enabled)
        // Synchronous opt-out blocks further processing immediately and survives restart.
        val prefs=context.getSharedPreferences(PREFS,Context.MODE_PRIVATE)
        val stored=prefs.edit().putBoolean(ENABLED,actual).commit()
        val accepted=actual && stored
        if (!accepted) { if(!stored) prefs.edit().putBoolean(ENABLED,false).apply();clear() }
        accepted
    }

    fun clear(): Unit = synchronized(lock) {
        _events.value = emptyList()
        seen.clear()
    }

    /** Explicit reviewed dialer hand-off only. Never ACTION_CALL or CALL_PHONE. */
    internal fun dialerIntent(number: String): Intent {
        require(number.matches(Regex("[+]?[0-9]{7,15}")))
        return Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", number, null))
    }

    fun hasRole(context: Context): Boolean = runCatching {
        val role = context.getSystemService(RoleManager::class.java) ?: return@runCatching false
        role.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING) && role.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
    }.getOrDefault(false)

    fun roleRequest(context: Context): Intent? {
        val role = context.getSystemService(RoleManager::class.java) ?: return null
        return if (role.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING) &&
            !role.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
        ) role.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING) else null
    }

    internal fun observeScreened(context: Context, event: CallEvent): Unit = synchronized(lock) {
        if (isEnabled(context) && hasRole(context)) {
            _events.value = CallObservationPolicy.append(_events.value, event)
        }
    }

    fun forgetMissedNotification(sbn: StatusBarNotification) = synchronized(lock) {
        seen.remove(sbn.key.hashCode())
    }

    /**
     * Call only from onNotificationPosted after overall monitoring consent is checked.
     * Returns true for the precise category (whether recorded or not); it is not a chat message.
     * Some dialers and older Android versions never emit this category; no fallback guess.
     */
    fun observeMissedNotification(context: Context, sbn: StatusBarNotification): Boolean {
        val notification = sbn.notification
        if (notification.category != CallObservationPolicy.MISSED_CATEGORY) return false
        synchronized(lock) {
            val dialer = runCatching {
                context.getSystemService(TelecomManager::class.java)?.defaultDialerPackage
            }.getOrNull()
            if (!CallObservationPolicy.acceptsMissedNotification(
                    sbn.packageName, notification.category, dialer, false,
                )) return false
            if (!isEnabled(context) || notification.flags and Notification.FLAG_GROUP_SUMMARY != 0) return true
            // Use transient hash only, not sbn.key or sender identity in stored event.
            val fingerprint = sbn.key.hashCode()
            if (!seen.add(fingerprint)) return true
            if (seen.size > 256) seen.remove(seen.first())
            val source = if (sbn.packageName == "com.whatsapp" || sbn.packageName == "com.whatsapp.w4b")
                "WhatsApp notification" else "Default dialer notification"
            _events.value = CallObservationPolicy.append(_events.value,
                CallEvent(CallKind.MISSED_NOTIFICATION, sbn.postTime, source = source))
        }
        return true
    }
}
