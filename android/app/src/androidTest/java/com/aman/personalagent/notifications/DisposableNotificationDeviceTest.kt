package com.aman.personalagent.notifications

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.aman.personalagent.R
import com.aman.personalagent.memory.CommunicationTasks
import org.junit.Assert.*
import org.junit.Assume.*
import org.junit.FixMethodOrder
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters
import java.util.UUID

/** Only a disposable, explicitly marked CI emulator. No notification-listener permission,
 * no real messages, and no app other than the v0.10 candidate is read or modified.
 */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class DisposableNotificationDeviceTest {
    private fun fixture() = InstrumentationRegistry.getInstrumentation().also { instrumentation ->
        val args=InstrumentationRegistry.getArguments()
        val emulator=Build.HARDWARE in setOf("ranchu","goldfish") ||
            Build.PRODUCT.startsWith("sdk_") || Build.FINGERPRINT.contains("generic")
        assumeTrue("Requires explicit disposable-emulator test flag",
            args.getString("personalAgentFixtureOnly")=="true" && emulator &&
                instrumentation.targetContext.packageName=="com.aman.personalagent.candidate.v10" &&
                Build.VERSION.SDK_INT>=33)
    }

    @Test fun a_deniedPermissionBlocksReminderAndNotificationListener() {
        val context=fixture().targetContext
        // A pre-granted permission is not evidence of the denial path. Report skipped on reused fixture.
        assumeFalse("Disposable candidate must begin without posting permission",
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED)
        assertFalse(NotificationManagerCompat.from(context).areNotificationsEnabled())
        assertFalse(CommunicationTasks.notificationsAllowed(context))
        assertFalse(NotificationBridge.systemGranted(context))
        assertFalse(NotificationBridge.isEnabled(context))
    }

    @Test fun b_explicitFixtureGrantAllowsOwnSyntheticPlatformNotification() {
        val instrumentation=fixture()
        val context=instrumentation.targetContext
        if(context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED) {
            // This branch is reachable only on the explicitly flagged disposable emulator above.
            instrumentation.uiAutomation.grantRuntimePermission(context.packageName,Manifest.permission.POST_NOTIFICATIONS)
        }
        assertEquals(PackageManager.PERMISSION_GRANTED,context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS))
        assertTrue(NotificationManagerCompat.from(context).areNotificationsEnabled())
        assertFalse("Posting permission must not grant access to other apps' notifications",NotificationBridge.systemGranted(context))
        val manager=requireNotNull(context.getSystemService(NotificationManager::class.java))
        val token=UUID.randomUUID().toString()
        val channel="personal_agent_fixture_"+token
        val id=token.hashCode()
        manager.createNotificationChannel(NotificationChannel(channel,"Synthetic test channel",NotificationManager.IMPORTANCE_LOW))
        try {
            val notice=NotificationCompat.Builder(context,channel)
                .setSmallIcon(R.drawable.ic_communicator)
                .setContentTitle("Synthetic Personal Agent fixture")
                .setContentText("Disposable emulator notification only")
                .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setAutoCancel(true).build()
            manager.notify(id,notice)
            val until=System.currentTimeMillis()+4000
            var observed=false
            while(System.currentTimeMillis()<until&&!observed) {
                // NotificationManager.activeNotifications contains only this application's own notifications.
                observed=manager.activeNotifications.any { it.id==id && it.notification.channelId==channel }
                if(!observed) Thread.sleep(50)
            }
            assertTrue("Own Android notification was not observed active",observed)
        } finally {
            manager.cancel(id)
            manager.deleteNotificationChannel(channel)
        }
        // The entire fresh CI AVD/candidate is disposable; never execute this grant against a real phone.
    }
}
