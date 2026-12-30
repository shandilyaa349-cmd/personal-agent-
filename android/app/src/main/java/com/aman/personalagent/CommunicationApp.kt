package com.aman.personalagent

import android.app.Application
import com.aman.personalagent.memory.LocalMemory
import com.aman.personalagent.notifications.NotificationBridge
import kotlinx.coroutines.*

class CommunicationApp : Application() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    override fun onCreate() {
        super.onCreate()
        scope.launch {
            runCatching { LocalMemory.dao(this@CommunicationApp).expire(System.currentTimeMillis() - 30L * 86_400_000L) }
        }
        NotificationBridge.onSafeMessage = { message ->
            if (LocalMemory.enabled(this)) scope.launch {
                // If the key is unavailable, fail closed. No message content is logged.
                runCatching { LocalMemory.save(this@CommunicationApp, message) }
            }
        }
    }
}
