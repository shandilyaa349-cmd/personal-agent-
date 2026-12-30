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
import java.util.UUID
import java.util.concurrent.TimeUnit

object CommunicationTasks {
    private const val SUMMARY = "local-daily-summary"
    private const val TAG = "communication-work"
    private fun wm(context: Context) = WorkManager.getInstance(context)
    fun enabled(context: Context) = !context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false) && context.getSharedPreferences("task_consent", Context.MODE_PRIVATE).getBoolean("enabled", false)
    fun setEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences("task_consent", Context.MODE_PRIVATE).edit().putBoolean("enabled", enabled).commit()
        if (!enabled) wm(context).cancelAllWorkByTag(TAG)
    }
    fun scheduleSummary(context: Context) {
        setEnabled(context, true)
        val req = PeriodicWorkRequestBuilder<SummaryWorker>(24, TimeUnit.HOURS)
            .setInitialDelay(24, TimeUnit.HOURS).addTag(TAG).build()
        wm(context).enqueueUniquePeriodicWork(SUMMARY, ExistingPeriodicWorkPolicy.KEEP, req)
    }
    suspend fun addReminder(context: Context, label: String, hours: Long) {
        require(hours in 1..168)
        addReminderMinutes(context,label,hours * 60)
    }
    suspend fun addReminderMinutes(context: Context, label: String, minutes: Long) {
        require(minutes in 1..10080)
        check(NotificationManagerCompat.from(context).areNotificationsEnabled()) { "Grant notification permission first" }
        check(!context.getSharedPreferences("agent_control",Context.MODE_PRIVATE).getBoolean("stopped",false))
        setEnabled(context, true)
        val id = UUID.randomUUID().toString()
        val c = MemoryCrypto.encrypt(label.take(240), id)
        val due = System.currentTimeMillis() + minutes * 60_000
        LocalMemory.dao(context).addReminder(ReminderRecord(id, due, c.bytes, c.nonce))
        val req = OneTimeWorkRequestBuilder<ReminderWorker>().setInitialDelay(minutes, TimeUnit.MINUTES)
            .setInputData(workDataOf("id" to id)).addTag(TAG).build()
        try { wm(context).enqueueUniqueWork("reminder-$id", ExistingWorkPolicy.KEEP, req).result.get(15, TimeUnit.SECONDS) } catch (e: Exception) { wm(context).cancelUniqueWork("reminder-$id"); LocalMemory.dao(context).deleteReminder(id); throw e }
    }
    fun cancelReminder(context: Context, id: String) { wm(context).cancelUniqueWork("reminder-$id") }
    fun notify(context: Context, id: Int, title: String, text: String): Boolean {
        if (!enabled(context)) return false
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
