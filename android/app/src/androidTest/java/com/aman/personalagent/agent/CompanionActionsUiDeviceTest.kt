package com.aman.personalagent.agent

import android.Manifest
import android.app.role.RoleManager
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.aman.personalagent.MainActivity
import com.aman.personalagent.calls.CallBridge
import com.aman.personalagent.notifications.NotificationBridge
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Actual disposable emulator UI only. No call placement, messaging, recording, or other file access. */
@RunWith(AndroidJUnit4::class)
class CompanionActionsUiDeviceTest {
    private val candidate="com.aman.personalagent.candidate.v13"
    private val permissionControllers=setOf("com.android.permissioncontroller","com.google.android.permissioncontroller")
    private fun fixture()=InstrumentationRegistry.getInstrumentation().also { inst ->
        val emulator=Build.HARDWARE in setOf("ranchu","goldfish") ||
            Build.PRODUCT.startsWith("sdk_") || Build.FINGERPRINT.contains("generic")
        assumeTrue("Explicit fresh disposable emulator only",
            InstrumentationRegistry.getArguments().getString("personalAgentFixtureOnly")=="true" &&
                emulator && inst.targetContext.packageName==candidate && Build.VERSION.SDK_INT>=33)
    }
    private fun reveal(device:UiDevice,selector:BySelector,up:Boolean=false):UiObject2 {
        repeat(25) {
            device.wait(Until.findObject(selector),400)?.let { return it }
            val x=device.displayWidth/2
            val low=device.displayHeight*72/100
            val high=device.displayHeight*25/100
            device.swipe(x,if(up) high else low,x,if(up) low else high,18)
            device.waitForIdle(400)
        }
        throw AssertionError("Expected fixture control not visible")
    }
    private fun waitPackage(device:UiDevice,packages:Set<String>,timeout:Long=7_000):String? {
        val end=SystemClock.elapsedRealtime()+timeout
        do {
            val current=device.currentPackageName
            if(current!=null && current in packages) return current
            SystemClock.sleep(100)
        } while(SystemClock.elapsedRealtime()<end)
        return null
    }
    private fun hideKeyboard(device:UiDevice) {
        if(device.hasObject(By.pkg("com.google.android.inputmethod.latin")) ||
            device.hasObject(By.pkg("com.android.inputmethod.latin"))) device.pressBack()
    }
    private fun enterReview(device:UiDevice,command:String) {
        val field=reveal(device,By.clazz("android.widget.EditText"))
        field.setText(command)
        device.waitForIdle(500)
        hideKeyboard(device)
        val button=reveal(device,By.text("Run / review command"))
        assertTrue(button.isEnabled)
        button.click()
        assertNotNull("Real action approval must be visible",
            device.wait(Until.findObject(By.text("Approve this action?")),5_000))
    }
    private fun clickDialog(device:UiDevice,label:String) {
        val button=device.wait(Until.findObject(By.text(label)),3000)
        assertNotNull("Expected dialog button",button)
        assertTrue(button!!.isEnabled)
        button.click()
        device.waitForIdle(500)
    }
    private fun status(device:UiDevice,phrase:String) {
        reveal(device,By.textContains(phrase),up=true)
    }

    @Test fun reviewedSettingsCancellationAndActualOsHandoff() {
        val inst=fixture()
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use {
            assertEquals(candidate,waitPackage(device,setOf(candidate)))
            enterReview(device,"open settings")
            assertNotNull(device.wait(Until.findObject(By.text("Open Android Settings.")),2000))
            clickDialog(device,"Cancel")
            assertTrue(device.wait(Until.gone(By.text("Approve this action?")),3000))
            assertEquals("Cancel must remain in the candidate",candidate,device.currentPackageName)
            // Reuse exact typed command; nothing runs without a fresh visible approval.
            reveal(device,By.text("Run / review command")).click()
            assertNotNull(device.wait(Until.findObject(By.text("Approve this action?")),3000))
            clickDialog(device,"Approve")
            assertEquals("Actual OS Settings handoff", "com.android.settings",
                waitPackage(device,setOf("com.android.settings")))
            // Do not modify settings; return to candidate immediately.
            device.pressBack()
            assertEquals(candidate,waitPackage(device,setOf(candidate)))
            status(device,"Approved action handed to Android. Completion in the other app is not confirmed.")
        }
    }

    @Test fun actualSystemDocumentPickerCancelDoesNotWrite() {
        val inst=fixture()
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use {
            enterReview(device,"document: Synthetic cancelled export")
            clickDialog(device,"Approve")
            val documents=setOf("com.android.documentsui","com.google.android.documentsui")
            assertNotNull("Android CreateDocument picker must actually open",
                waitPackage(device,documents))
            // No directory selection, no file access, no Save.
            device.pressBack()
            assertEquals(candidate,waitPackage(device,setOf(candidate)))
            status(device,"Document export cancelled.")
        }
    }

    @Test fun actualMicrophonePermissionDenialKeepsVoiceMuted() {
        val inst=fixture()
        val context=inst.targetContext
        // Never start this workflow with a pre-granted microphone permission.
        assertNotEquals("Fresh candidate must start with microphone denied",PackageManager.PERMISSION_GRANTED,
            context.checkSelfPermission(Manifest.permission.RECORD_AUDIO))
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use {
            assertNotNull(device.wait(Until.findObject(By.text("VOICE MUTED")),3000))
            clickDialog(device,"UNMUTE")
            assertNotNull(device.wait(Until.findObject(By.text("MUTE")),3000))
            reveal(device,By.text("Speak command offline")).click()
            assertNotNull("Actual Android permission controller required",
                waitPackage(device,permissionControllers))
            val denied=permissionControllers.firstNotNullOfOrNull { pkg ->
                device.findObject(By.res(pkg,"permission_deny_button"))
            } ?: device.findObject(By.text("Don't allow")) ?: device.findObject(By.text("Don\u2019t allow"))
            assertNotNull("Explicit denial control missing",denied)
            denied!!.click()
            assertEquals(candidate,waitPackage(device,setOf(candidate)))
            assertNotEquals(PackageManager.PERMISSION_GRANTED,context.checkSelfPermission(Manifest.permission.RECORD_AUDIO))
            assertNotNull("Voice must visibly return to muted",device.wait(Until.findObject(By.text("VOICE MUTED")),3000))
            status(device,"Microphone permission denied. No recording or speech recognition started.")
        }
    }

    @Test fun supportedCallScreeningRequestReturnsWithoutRoleOrObservation() {
        val inst=fixture()
        val context=inst.targetContext
        assertFalse(CallBridge.hasRole(context))
        assertFalse(NotificationBridge.systemGranted(context))
        assertFalse(CallBridge.isEnabled(context))
        val device=UiDevice.getInstance(inst)
        val role=context.getSystemService(RoleManager::class.java)
        val available=role?.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING)==true
        ActivityScenario.launch(MainActivity::class.java).use {
            clickDialog(device,"Setup")
            reveal(device,By.text("Request screening role")).click()
            if(available) {
                // Cancel the system chooser, never select or approve a role.
                val controller=waitPackage(device,permissionControllers,5000)
                if(controller!=null) device.pressBack()
                assertEquals("Never interact with an unrecognized role chooser",candidate,waitPackage(device,setOf(candidate)))
                status(device,"Call-screening role not granted")
            } else status(device,"Screening role unavailable")
            assertFalse(CallBridge.hasRole(context))
            assertFalse(CallBridge.isEnabled(context))
            assertTrue(CallBridge.events.value.isEmpty())
        }
    }
}
