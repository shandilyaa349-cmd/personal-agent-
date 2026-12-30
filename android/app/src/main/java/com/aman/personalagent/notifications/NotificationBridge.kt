package com.aman.personalagent.notifications

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationManager
import android.content.ComponentName
import com.aman.personalagent.agent.PermissionGate
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Process
import android.os.UserManager
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class PendingMessage(
    val id: String,
    val conversationId: String,
    val packageName: String,
    val title: String,
    val text: String,
    val postedAt: Long,
    val canReply: Boolean,
    val allowed: Boolean
)

enum class SendResult { DISPATCHED, STOPPED, NOT_ALLOWED, STALE, UNSUPPORTED, SENSITIVE, FAILED }

/** Notification excerpts only. No private APIs, no access to full WhatsApp history.
 * Only a user-approved send may invoke an active notification's reply action.
 */
object NotificationBridge {
    private const val PREFS = "notification_consent"
    private const val MAX_AGE_MS = 5 * 60_000L
    private const val MAX_PENDING = 50
    private val _messages = MutableStateFlow<List<PendingMessage>>(emptyList())
    val messages: StateFlow<List<PendingMessage>> = _messages.asStateFlow()
    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected.asStateFlow()
    private var service: WhatsAppNotificationListener? = null
    private val pendingKeys = mutableMapOf<String, String>()
    private val consumed = LinkedHashSet<String>()
    private val recorded = LinkedHashSet<String>()
    @Volatile var onSafeMessage: ((PendingMessage) -> Unit)? = null

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private fun stopped(context: Context) = context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false)
    fun systemGranted(context: Context): Boolean = runCatching {
        context.getSystemService(NotificationManager::class.java)?.isNotificationListenerAccessGranted(
            ComponentName(context,WhatsAppNotificationListener::class.java)) == true
    }.getOrDefault(false)
    fun isEnabled(context: Context) = PermissionGate.monitorAllowed(stopped(context),systemGranted(context),prefs(context).getBoolean("enabled",false))
    @Synchronized fun setEnabled(context: Context, enabled: Boolean): Boolean {
        val actual=PermissionGate.monitorAllowed(stopped(context),systemGranted(context),enabled)
        val persisted=prefs(context).edit().putBoolean("enabled",actual).commit()
        val accepted=actual && persisted
        if (!accepted) {
            if(!persisted) prefs(context).edit().putBoolean("enabled",false).apply()
            pendingKeys.clear()
            _messages.value = emptyList()
        }
        return accepted
    }

    fun reconcileSystemPermission(context: Context) { if (!systemGranted(context) || stopped(context)) setEnabled(context,false) }

    @Synchronized fun revokeAllConversations(context: Context) {
        val settings = prefs(context)
        val edit = settings.edit().putBoolean("enabled", false)
        settings.all.keys.filter { it.startsWith("allow:") }.forEach { edit.remove(it) }
        edit.commit()
        pendingKeys.clear()
        _messages.value = emptyList()
    }

    fun isConversationAllowed(context: Context, id: String) =
        prefs(context).getBoolean("allow:$id", false)

    /** Granting consent does not ingest old notifications. A fresh message must arrive. */
    @Synchronized fun allowConversation(context: Context, id: String, allowed: Boolean) {
        if (!id.matches(Regex("[a-f0-9]{64}"))) return
        prefs(context).edit().putBoolean("allow:$id", allowed).commit()
        val affected = _messages.value.filter { it.conversationId == id }.map { it.id }
        affected.forEach { pendingKeys.remove(it) }
        _messages.value = _messages.value.filterNot { it.conversationId == id }
    }

    @Synchronized internal fun attach(listener: WhatsAppNotificationListener) {
        service = listener
        _connected.value = true
        _messages.value = emptyList()
        pendingKeys.clear()
    }
    @Synchronized internal fun detach(listener: WhatsAppNotificationListener) {
        if (service !== listener) return
        service = null
        _connected.value = false
        _messages.value = emptyList()
        pendingKeys.clear()
    }

    private data class Extracted(val row: PendingMessage, val action: Notification.Action?, val input: RemoteInput?, val eventId: String)
    private fun extract(context: Context, sbn: StatusBarNotification): Extracted? {
        if (sbn.packageName !in setOf("com.whatsapp", "com.whatsapp.w4b") || sbn.user != Process.myUserHandle()) return null
        val n = sbn.notification
        if ((n.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return null
        val style = NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(n) ?: return null
        if (style.isGroupConversation) return null
        val msg = style.messages.lastOrNull() ?: return null
        if (msg.dataUri != null || msg.dataMimeType != null) return null
        val sender = msg.person ?: return null // self messages do not have a sender
        val senderIdentity = sender.key?.takeIf { it.isNotBlank() } ?: sender.uri
        val serial = context.getSystemService(UserManager::class.java)?.getSerialNumberForUser(sbn.user) ?: return null
        if (serial < 0) return null
        val conversation = ReplySafety.exactConversation(sbn.packageName, serial.toString(), n.shortcutId, senderIdentity) ?: return null
        val title = sender.name?.toString()?.takeIf { ReplySafety.safe(it) && it.length <= 100 } ?: return null
        val allowed = isConversationAllowed(context, conversation)
        val text = msg.text?.toString() ?: return null
        if (!ReplySafety.safe(text)) return null
        val now = System.currentTimeMillis()
        // Refuse old message re-posts; use original message timestamp, not only notification timestamp.
        if (now - msg.timestamp !in 0..MAX_AGE_MS || now - sbn.postTime !in 0..MAX_AGE_MS) return null
        val actions = n.actions.orEmpty().filter {
            it.semanticAction == Notification.Action.SEMANTIC_ACTION_REPLY &&
                it.actionIntent?.creatorPackage == sbn.packageName &&
                it.remoteInputs?.size == 1 && it.remoteInputs?.singleOrNull()?.allowFreeFormInput == true
        }
        val action = actions.singleOrNull()
        val input = action?.remoteInputs?.singleOrNull()
        val eventId = ReplySafety.digest(conversation, msg.timestamp.toString(), text)
        val id = ReplySafety.digest(eventId, sbn.key, sbn.postTime.toString())
        return Extracted(PendingMessage(id, conversation, sbn.packageName, title, if (allowed) text else "",
            msg.timestamp, allowed && action != null && input != null, allowed), action, input, eventId)
    }

    @Synchronized internal fun posted(listener: WhatsAppNotificationListener, sbn: StatusBarNotification) {
        if (service !== listener || !isEnabled(listener) || sbn.user != Process.myUserHandle()) return
        if (com.aman.personalagent.calls.CallBridge.observeMissedNotification(listener, sbn)) return
        val extracted = runCatching { extract(listener, sbn) }.getOrNull()
        val oldIds = pendingKeys.filterValues { it == sbn.key }.keys.toList()
        oldIds.forEach { pendingKeys.remove(it) }
        val remaining = _messages.value.filterNot { it.id in oldIds }
        val row = extracted?.row
        if (extracted == null || row == null || extracted.eventId in consumed) {
            _messages.value = remaining
            return
        }
        pendingKeys[row.id] = sbn.key
        val current = (listOf(row) + remaining.filterNot { it.id == row.id }).take(MAX_PENDING)
        val ids = current.map { it.id }.toSet()
        pendingKeys.keys.retainAll(ids)
        _messages.value = current
        if (row.allowed && recorded.add(extracted.eventId)) {
            while (recorded.size > 500) recorded.remove(recorded.first())
            runCatching { onSafeMessage?.invoke(row) }
        }
    }
    @Synchronized internal fun removed(listener: WhatsAppNotificationListener, sbn: StatusBarNotification) {
        if (service !== listener) return
        com.aman.personalagent.calls.CallBridge.forgetMissedNotification(sbn)
        val ids = pendingKeys.filterValues { it == sbn.key }.keys.toList()
        ids.forEach { pendingKeys.remove(it) }
        _messages.value = _messages.value.filterNot { it.id in ids }
    }

    /** Must be called from an explicit user confirmation UI while unlocked.
     * DISPATCHED means Android accepted the PendingIntent, not delivery confirmation.
     */
    @Synchronized fun sendApproved(context: Context, messageId: String, text: String): SendResult {
        if (!isEnabled(context)) return SendResult.STOPPED
        if (!ReplySafety.safe(text)) return SendResult.SENSITIVE
        val kg = context.getSystemService(KeyguardManager::class.java)
        if (kg == null || kg.isDeviceLocked) return SendResult.NOT_ALLOWED
        val current = service ?: return SendResult.UNSUPPORTED
        val row = _messages.value.singleOrNull { it.id == messageId } ?: return SendResult.STALE
        if (!row.allowed || !isConversationAllowed(context, row.conversationId)) return SendResult.NOT_ALLOWED
        if (!row.canReply) return SendResult.UNSUPPORTED
        if (System.currentTimeMillis() - row.postedAt !in 0..MAX_AGE_MS) return SendResult.STALE
        val key = pendingKeys[messageId] ?: return SendResult.STALE
        // Re-resolve the exact live notification, rather than retaining a stale PendingIntent.
        val live = runCatching { current.activeNotifications.singleOrNull { it.key == key } }.getOrNull()
            ?: return SendResult.STALE
        val fresh = runCatching { extract(context, live) }.getOrNull() ?: return SendResult.STALE
        if (fresh.row != row || fresh.eventId in consumed) return SendResult.STALE
        val action = fresh.action ?: return SendResult.UNSUPPORTED
        val input = fresh.input ?: return SendResult.UNSUPPORTED
        val intent = Intent()
        RemoteInput.addResultsToIntent(arrayOf(input), intent, Bundle().apply { putCharSequence(input.resultKey, text) })
        // Consume before dispatch, including ambiguous failures. Never retry automatically.
        consumed.add(fresh.eventId)
        while (consumed.size > 500) consumed.remove(consumed.first())
        pendingKeys.remove(messageId)
        _messages.value = _messages.value.filterNot { it.id == messageId }
        return try {
            action.actionIntent.send(context, 0, intent)
            SendResult.DISPATCHED
        } catch (_: PendingIntent.CanceledException) {
            SendResult.STALE
        } catch (_: Exception) {
            SendResult.FAILED
        }
    }
}

class WhatsAppNotificationListener : NotificationListenerService() {
    override fun onListenerConnected() = NotificationBridge.attach(this)
    override fun onListenerDisconnected() = NotificationBridge.detach(this)
    override fun onDestroy() {
        NotificationBridge.detach(this)
        super.onDestroy()
    }
    override fun onNotificationPosted(sbn: StatusBarNotification) = NotificationBridge.posted(this, sbn)
    override fun onNotificationRemoved(sbn: StatusBarNotification) = NotificationBridge.removed(this, sbn)
}
