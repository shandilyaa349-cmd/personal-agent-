package com.aman.personalagent.memory

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.*
import com.aman.personalagent.R
import com.aman.personalagent.agent.PermissionGate
import com.aman.personalagent.agent.ConsentEpoch
import java.util.UUID
import java.util.concurrent.TimeUnit

object CommunicationTasks {
    private const val SUMMARY = "local-daily-summary"
    private const val TAG = "communication-work"
    private val consentLock=Any()
    private val consentEpoch=ConsentEpoch()
    private fun wm(context: Context) = WorkManager.getInstance(context)
    fun enabled(context: Context) = !context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false) && context.getSharedPreferences("task_consent", Context.MODE_PRIVATE).getBoolean("enabled", false)
    fun notificationsAllowed(context: Context): Boolean = PermissionGate.reminderAllowed(
        context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false),
        NotificationManagerCompat.from(context).areNotificationsEnabled())
    fun setEnabled(context: Context, enabled: Boolean): Unit = synchronized(consentLock) {
        if (enabled) check(notificationsAllowed(context)) { "Notifications are unavailable or agent is stopped" }
        else consentEpoch.invalidate()
        val prefs=context.getSharedPreferences("task_consent",Context.MODE_PRIVATE)
        val stored=prefs.edit().putBoolean("enabled",enabled).commit()
        if (!enabled) wm(context).cancelAllWorkByTag(TAG)
        if (!stored && enabled) {
            prefs.edit().putBoolean("enabled",false).apply()
            error("Reminder consent could not be stored")
        }
    }
    private fun beginSchedule(context: Context): Long = synchronized(consentLock) {
        check(notificationsAllowed(context))
        consentEpoch.issue()
    }
    private fun checkSchedule(context: Context,ticket: Long) = synchronized(consentLock) {
        check(consentEpoch.current(ticket) && notificationsAllowed(context)) { "Scheduling consent expired" }
    }
    private fun completeSchedule(context: Context,ticket: Long) = synchronized(consentLock) {
        checkSchedule(context,ticket)
        setEnabled(context,true)
    }
    fun scheduleSummary(context: Context) {
        val ticket=beginSchedule(context)
        val req = PeriodicWorkRequestBuilder<SummaryWorker>(24, TimeUnit.HOURS)
            .setInitialDelay(24, TimeUnit.HOURS).addTag(TAG).build()
        try {
            wm(context).enqueueUniquePeriodicWork(SUMMARY, ExistingPeriodicWorkPolicy.KEEP, req).result.get(15, TimeUnit.SECONDS)
            completeSchedule(context,ticket)
        } catch (error: Exception) {
            wm(context).cancelUniqueWork(SUMMARY)
            throw error
        }
    }
    suspend fun addReminder(context: Context, label: String, hours: Long) {
        require(hours in 1..168)
        addReminderMinutes(context,label,hours * 60)
    }
    suspend fun addReminderMinutes(context: Context, label: String, minutes: Long) {
        require(minutes in 1..10080)
        val ticket=beginSchedule(context)
        val id = UUID.randomUUID().toString()
        val c = MemoryCrypto.encrypt(label.take(240), id)
        val due = System.currentTimeMillis() + minutes * 60_000
        checkSchedule(context,ticket)
        LocalMemory.dao(context).addReminder(ReminderRecord(id, due, c.bytes, c.nonce))
        val req = OneTimeWorkRequestBuilder<ReminderWorker>().setInitialDelay(minutes, TimeUnit.MINUTES)
            .setInputData(workDataOf("id" to id)).addTag(TAG).build()
        try {
            checkSchedule(context,ticket)
            wm(context).enqueueUniqueWork("reminder-$id", ExistingWorkPolicy.KEEP, req).result.get(15, TimeUnit.SECONDS)
            completeSchedule(context,ticket)
        } catch (e: Exception) { wm(context).cancelUniqueWork("reminder-$id"); LocalMemory.dao(context).deleteReminder(id); throw e }
    }
    fun cancelReminder(context: Context, id: String) { wm(context).cancelUniqueWork("reminder-$id") }
    fun notify(context: Context, id: Int, title: String, text: String): Boolean {
        if (!enabled(context) || !notificationsAllowed(context)) return false
        if (android.os.Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return false
        val channel = "communication-summary"
        context.getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(channel, "Communication reminders", NotificationManager.IMPORTANCE_DEFAULT))
        val notification = NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_communicator).setContentTitle(title).setContentText(text)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setAutoCancel(true).build()
        return runCatching { NotificationManagerCompat.from(context).notify(id, notification); true }.getOrDefault(false)
    }
}
class SummaryWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        if (!CommunicationTasks.enabled(applicationContext) || !LocalMemory.enabled(applicationContext)) return Result.success()
        val (total, high) = LocalMemory.summary(applicationContext)
        CommunicationTasks.notify(applicationContext, 31, "Daily communication review", "$total retained messages, $high prioritized. Open the app to review.")
        return Result.success()
    }
}
class ReminderWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        if (!CommunicationTasks.enabled(applicationContext)) return Result.success()
        val id = inputData.getString("id") ?: return Result.failure()
        val row = LocalMemory.dao(applicationContext).getReminder(id) ?: return Result.success()
        if (row.done) return Result.success()
        // Never put conversation text, phone number or sensitive details into a notification.
        CommunicationTasks.notify(applicationContext, id.hashCode(), "Follow-up reminder", "Open Personal Agent to review your task.")
        return Result.success()
    }
}
