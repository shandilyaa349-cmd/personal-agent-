package com.aman.personalagent.agent

import android.Manifest
import android.app.role.RoleManager
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.lifecycle.Lifecycle
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.aman.personalagent.MainActivity
import com.aman.personalagent.calls.CallBridge
import com.aman.personalagent.notifications.NotificationBridge
import com.aman.personalagent.testing.awaitResumedCandidate
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Actual disposable emulator UI only. No call placement, messaging, recording, or other file access. */
@RunWith(AndroidJUnit4::class)
class CompanionActionsUiDeviceTest {
    // Empty rule does not launch an Activity before the explicit disposable-device guard.
    @get:Rule val compose=createEmptyComposeRule()
    private val candidate="com.aman.personalagent.candidate.v13"
    private val permissionControllers=setOf("com.android.permissioncontroller","com.google.android.permissioncontroller")
    private fun fixture()=InstrumentationRegistry.getInstrumentation().also { inst ->
        val emulator=Build.HARDWARE in setOf("ranchu","goldfish") ||
            Build.PRODUCT.startsWith("sdk_") || Build.FINGERPRINT.contains("generic")
        assumeTrue("Explicit fresh disposable emulator only",
            InstrumentationRegistry.getArguments().getString("personalAgentFixtureOnly")=="true" &&
                emulator && inst.targetContext.packageName==candidate && Build.VERSION.SDK_INT>=33)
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
    private fun awaitCandidate(scenario:ActivityScenario<MainActivity>,stage:String) {
        awaitResumedCandidate(scenario,candidate,stage)
        compose.waitForIdle()
        // The candidate must expose a displayed real Compose UI, not just a
        // cached package or lifecycle record. The exact outcome is checked next.
        try { compose.onNodeWithTag("companion-status").assertIsDisplayed() }
        catch(failure:AssertionError) { throw AssertionError("[$stage] Candidate UI not displayed",failure) }
    }
    private fun scroll(tag:String):SemanticsNodeInteraction {
        compose.onNodeWithTag("companion-list").performScrollToNode(hasTestTag(tag))
        return compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed()
    }
    private fun enterReview(command:String) {
        val field=scroll("companion-command")
        field.performTextReplacement(command)
        field.assertTextContains(command)
        // Execute the actual Compose button semantic action, not a coordinate on its text child.
        scroll("companion-run-command").assertIsEnabled().performClick()
        compose.onNodeWithTag("companion-review-title").assertIsDisplayed().assertTextEquals("Approve this action?")
    }
    private fun action(tag:String) {
        compose.onNodeWithTag(tag).assertIsDisplayed().assertIsEnabled().performClick()
    }
    private fun status(phrase:String) {
        // The persistent status banner must be visible immediately after a native handoff,
        // without scrolling the task list or relying on a clipped semantics node.
        compose.waitUntil(5000) {
            compose.onAllNodes(hasTestTag("companion-status") and hasText(phrase,substring=true))
                .fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithTag("companion-status").assertIsDisplayed().assertTextContains(phrase,substring=true)
    }
    private fun systemDeny(device:UiDevice):UiObject2 {
        // Runtime permission controller can overlay the app without replacing its
        // top-level package. Require the actual system-owned deny control.
        for(pkg in permissionControllers) {
            device.wait(Until.findObject(By.res(pkg,"permission_deny_button")),3000)?.let {
                // Google permissioncontroller legitimately uses AOSP resource
                // namespaces on Google APIs images. Verify actual owner instead.
                assertTrue("Deny control must be owned by a real permission controller",
                    it.applicationPackage in permissionControllers)
                return it
            }
        }
        for(label in listOf("Don't allow","Don\u2019t allow")) {
            val node=device.findObject(By.text(label))
            val owner=node?.applicationPackage
            if(node!=null && owner!=null && owner in permissionControllers) return node
        }
        throw AssertionError("Actual Android permission controller denial control missing")
    }

    private fun roleDeniedVisible():Boolean = runCatching {
        compose.onAllNodes(hasTestTag("companion-status") and
            hasText("Call-screening role not granted",substring=true)).fetchSemanticsNodes().isNotEmpty()
    }.getOrDefault(false)

    private fun finishRoleRequest(device:UiDevice,scenario:ActivityScenario<MainActivity>) {
        // Some devices return denial immediately; otherwise cancel an observed,
        // actual system-owned role chooser. Do not press Back in candidate/launcher.
        val deadline=SystemClock.elapsedRealtime()+10_000
        var cancelled=false
        while(SystemClock.elapsedRealtime()<deadline) {
            if(scenario.state==Lifecycle.State.RESUMED && roleDeniedVisible()) break
            if(!cancelled) {
                val dismiss=listOf("Cancel","Don't allow","Don\u2019t allow","No thanks","Not now")
                    .asSequence().mapNotNull { device.findObject(By.text(it)) }
                    .firstOrNull { it.applicationPackage in permissionControllers }
                if(dismiss!=null) { dismiss.click();cancelled=true }
                else {
                    val current=device.currentPackageName
                    if(current!=null && current in permissionControllers &&
                        device.hasObject(By.pkg(current))) {
                        device.pressBack();cancelled=true
                    }
                }
            }
            SystemClock.sleep(150)
        }
        // Require real resumed and displayed candidate after the actual role request.
        awaitCandidate(scenario,"role_return")
        status("Call-screening role not granted")
    }

    @Test fun reviewedSettingsCancellationAndActualOsHandoff() {
        val inst=fixture();val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            awaitCandidate(scenario,"settings_initial")
            enterReview("open settings")
            compose.onNodeWithText("Open Android Settings.").assertIsDisplayed()
            action("companion-review-cancel")
            compose.onNodeWithTag("companion-review-title").assertDoesNotExist()
            awaitCandidate(scenario,"settings_cancel")
            scroll("companion-run-command").assertIsEnabled().performClick()
            compose.onNodeWithTag("companion-review-title").assertIsDisplayed()
            action("companion-review-approve")
            assertEquals("Actual OS Settings handoff","com.android.settings",
                waitPackage(device,setOf("com.android.settings")))
            device.pressBack()
            awaitCandidate(scenario,"settings_return")
            status("Approved action handed to Android. Completion in the other app is not confirmed.")
        }
    }

    @Test fun actualSystemDocumentPickerCancelDoesNotWrite() {
        val inst=fixture();val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            awaitCandidate(scenario,"document_initial")
            enterReview("document: Synthetic cancelled export")
            action("companion-review-approve")
            assertNotNull("Android CreateDocument picker must actually open",
                waitPackage(device,setOf("com.android.documentsui","com.google.android.documentsui")))
            device.pressBack()
            awaitCandidate(scenario,"document_return")
            status("Document export cancelled.")
        }
    }

    @Test fun actualMicrophonePermissionDenialKeepsVoiceMuted() {
        val inst=fixture();val context=inst.targetContext
        assertNotEquals("Fresh candidate must start with microphone denied",PackageManager.PERMISSION_GRANTED,
            context.checkSelfPermission(Manifest.permission.RECORD_AUDIO))
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            awaitCandidate(scenario,"microphone_initial")
            compose.onNodeWithTag("companion-voice-state").assertTextEquals("VOICE MUTED")
            action("companion-voice-toggle")
            compose.onNodeWithTag("companion-voice-toggle").assertTextEquals("MUTE")
            scroll("companion-speak-command").assertIsEnabled().performClick()
            systemDeny(device).click()
            awaitCandidate(scenario,"microphone_return")
            assertNotEquals(PackageManager.PERMISSION_GRANTED,context.checkSelfPermission(Manifest.permission.RECORD_AUDIO))
            compose.onNodeWithTag("companion-voice-state").assertTextEquals("VOICE MUTED")
            status("Microphone permission denied. No recording or speech recognition started.")
        }
    }

    @Test fun supportedCallScreeningRequestReturnsWithoutRoleOrObservation() {
        val inst=fixture();val context=inst.targetContext
        assertFalse(CallBridge.hasRole(context))
        assertFalse(NotificationBridge.systemGranted(context))
        assertFalse(CallBridge.isEnabled(context))
        val device=UiDevice.getInstance(inst)
        val role=context.getSystemService(RoleManager::class.java)
        val available=role?.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING)==true
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            awaitCandidate(scenario,"role_initial")
            action("companion-nav-Setup")
            scroll("companion-screening-request").assertIsEnabled().performClick()
            if(available) finishRoleRequest(device,scenario)
            else status("Screening role unavailable")
            assertFalse(CallBridge.hasRole(context))
            assertFalse(CallBridge.isEnabled(context))
            assertTrue(CallBridge.events.value.isEmpty())
        }
    }
}
