package com.aman.personalagent.pairing

import android.os.Build
import android.os.Bundle
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.aman.personalagent.MainActivity
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Real candidate UI, real signed localhost TLS; only opted-in disposable CI emulator. */
@RunWith(AndroidJUnit4::class)
class BackgroundChatUiFixtureDeviceTest {
    private val text="Write a short synthetic orchard note"
    private val response="Synthetic background response from hosted UI fixture."
    private fun fixture()=InstrumentationRegistry.getInstrumentation().also { inst ->
        val args=InstrumentationRegistry.getArguments()
        val emulator=Build.HARDWARE in setOf("ranchu","goldfish") ||
            Build.PRODUCT.startsWith("sdk_") || Build.FINGERPRINT.contains("generic")
        assumeTrue("Explicit disposable background-chat fixture only",
            args.getString("personalAgentFixtureOnly")=="true" &&
            args.getString("backgroundChatFixtureOnly")=="true" && emulator &&
            inst.targetContext.packageName=="com.aman.personalagent.candidate.v13")
    }
    private fun emit(vararg values:Pair<String,String>) {
        InstrumentationRegistry.getInstrumentation().sendStatus(2,Bundle().apply {
            values.forEach { (key,value)->putString(key,value) }
        })
    }
    private fun reveal(device:UiDevice,text:String,contains:Boolean=false):UiObject2 {
        val selector=if(contains) By.textContains(text) else By.text(text)
        repeat(32) {
            device.wait(Until.findObject(selector),400)?.let { return it }
            val x=device.displayWidth/2
            device.swipe(x,device.displayHeight*72/100,x,device.displayHeight*25/100,18)
            device.waitForIdle(500)
        }
        throw AssertionError("Expected synthetic UI control not visible")
    }
    private fun setupScreen(device: UiDevice) {
        val setup=device.wait(Until.findObject(By.text("Setup")),5000)
        assertNotNull("Candidate Setup navigation is missing",setup)
        setup!!.click()
        device.waitForIdle(1000)
    }

    @Test fun prepareBackgroundIdentity() {
        val inst=fixture()
        val client=PhonePairingClient(inst.targetContext,stopped={false})
        // No preexisting stable or user identity may be modified; CI is a fresh candidate.
        assertNull(client.grant())
        val public=client.createIdentity()
        emit("fixture_public" to public,"fixture_fingerprint" to client.fingerprint(public))
    }

    @Test fun submitThroughUi() {
        val inst=fixture()
        val args=InstrumentationRegistry.getArguments()
        val client=PhonePairingClient(inst.targetContext,stopped={false})
        val offer=String(PhoneProtocol.decode(requireNotNull(args.getString("fixtureOffer")),12000),Charsets.UTF_8)
        val pin=requireNotNull(args.getString("fixturePin"))
        val reviewed=client.prepareOffer(offer)
        assertEquals(pin,reviewed.certificate)
        val grant=client.enroll(reviewed,pin)
        val operation=grant.scopes.single { it.startsWith("chat.submit:") }
        val sid=operation.substringAfter(':')
        assertEquals(listOf("chat.submit:"+sid,"chat_progress.read:"+sid,"session.read:"+sid).sorted(),grant.scopes)
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use {
            setupScreen(device)
            reveal(device,"Background assistant chat")
            var fields=device.findObjects(By.clazz("android.widget.EditText"))
            if(fields.isEmpty()) {
                reveal(device,"Send background message")
                fields=device.findObjects(By.clazz("android.widget.EditText"))
            }
            assertEquals("Exactly one fixture chat input should be visible",1,fields.size)
            fields.single().setText(text)
            device.waitForIdle(500)
            if(device.hasObject(By.pkg("com.google.android.inputmethod.latin")) ||
                device.hasObject(By.pkg("com.android.inputmethod.latin"))) device.pressBack()
            val button=reveal(device,"Send background message")
            assertTrue(button.isEnabled)
            button.click()
            reveal(device,"Last acceptance: queued",contains=true)
            // Acceptance only. No model output is expected before the host gate opens.
            assertFalse(device.hasObject(By.text(response)))
        }
        emit("fixture_background_device" to grant.deviceId,"fixture_background_ui_submitted" to "true")
    }

    @Test fun reopenAndRefreshUi() {
        val inst=fixture()
        val client=PhonePairingClient(inst.targetContext,stopped={false})
        val grant=requireNotNull(client.grant())
        assertTrue(grant.scopes.any { it.startsWith("chat.submit:") })
        val device=UiDevice.getInstance(inst)
        ActivityScenario.launch(MainActivity::class.java).use {
            setupScreen(device)
            val refresh=reveal(device,"Refresh chat and progress")
            assertTrue(refresh.isEnabled)
            refresh.click()
            reveal(device,"Laptop turn 1: completed")
            reveal(device,text)
            reveal(device,response)
        }
        // Dispose only this fresh test identity after the UI proved real signed refresh.
        client.forget()
        emit("fixture_background_ui_reopened" to "true","fixture_background_device" to grant.deviceId)
    }
}
