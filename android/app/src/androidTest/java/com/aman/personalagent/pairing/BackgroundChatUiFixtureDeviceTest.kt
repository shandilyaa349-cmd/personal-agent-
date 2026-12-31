package com.aman.personalagent.pairing

import android.os.Build
import android.os.Bundle
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.aman.personalagent.MainActivity
import com.aman.personalagent.testing.awaitFocusedCandidate
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Real candidate UI, real signed localhost TLS; only opted-in disposable CI emulator. */
@RunWith(AndroidJUnit4::class)
class BackgroundChatUiFixtureDeviceTest {
    // Empty rule does not open an Activity before the explicit disposable guard.
    @get:Rule val compose=createEmptyComposeRule()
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
    private class StageFailure(name:String,cause:Throwable):AssertionError("PA_BACKGROUND_STAGE="+name,cause)
    private fun <T> stage(name:String, block:()->T):T = try { block() }
        catch (known:StageFailure) { throw known }
        catch (failure:Throwable) {
            // The host reports only this allowlisted stage; never relay device payloads or stacks.
            throw StageFailure(name,failure)
        }
    private fun waitTag(tag:String) {
        compose.waitUntil(10_000) { compose.onAllNodesWithTag(tag).fetchSemanticsNodes().size==1 }
    }
    private fun scroll(tag:String):SemanticsNodeInteraction {
        waitTag(tag)
        return compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed()
    }
    private fun waitVisibleText(value:String) {
        compose.waitUntil(10_000) { compose.onAllNodesWithText(value).fetchSemanticsNodes().size==1 }
        compose.onNodeWithText(value).performScrollTo().assertIsDisplayed().assertTextEquals(value)
    }
    private fun setupScreen() {
        compose.onNodeWithTag("companion-nav-Setup").assertIsDisplayed().assertIsEnabled().performClick()
        compose.waitForIdle()
    }
    private fun showPairingPanel() {
        // First compose the last large list item; then target descendants by their
        // own semantics and explicitly bring each into view, even if clipped.
        compose.onNodeWithTag("companion-list").performScrollToNode(hasTestTag("companion-phone-pairing"))
        compose.waitForIdle()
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
        val grant=stage("enroll") {
            val offer=String(PhoneProtocol.decode(requireNotNull(args.getString("fixtureOffer")),12000),Charsets.UTF_8)
            val pin=requireNotNull(args.getString("fixturePin"))
            val reviewed=client.prepareOffer(offer)
            assertEquals(pin,reviewed.certificate)
            val grant=client.enroll(reviewed,pin)
            val operation=grant.scopes.single { it.startsWith("chat.submit:") }
            val sid=operation.substringAfter(':')
            assertEquals(listOf("chat.submit:"+sid,"chat_progress.read:"+sid,"session.read:"+sid).sorted(),grant.scopes)
            grant
        }
        stage("submit_activity") {
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                stage("submit_setup") { awaitFocusedCandidate(scenario,"com.aman.personalagent.candidate.v13"); setupScreen() }
                stage("submit_pairing_panel") {
                    showPairingPanel()
                    waitVisibleText("Background assistant chat")
                }
                stage("submit_input") {
                    val field=scroll("companion-chat-input").assertIsEnabled()
                    field.performTextReplacement(text)
                    field.assertTextContains(text)
                }
                stage("submit_send") {
                    scroll("companion-chat-send").assertIsEnabled()
                        .assertTextEquals("Send background message").performClick()
                }
                stage("submit_receipt") {
                    compose.waitUntil(10_000) {
                        compose.onAllNodes(hasTestTag("companion-chat-acceptance") and hasText("Last acceptance: queued"))
                            .fetchSemanticsNodes().size==1
                    }
                    scroll("companion-chat-acceptance").assertTextEquals("Last acceptance: queued")
                }
                // Acceptance only. No model output is expected before the host gate opens.
                stage("submit_no_response") { compose.onNodeWithText(response).assertDoesNotExist() }
            }
        }
        emit("fixture_background_device" to grant.deviceId,"fixture_background_ui_submitted" to "true")
    }

    @Test fun reopenAndRefreshUi() {
        val inst=fixture()
        val client=PhonePairingClient(inst.targetContext,stopped={false})
        val grant=stage("reopen_grant") {
            requireNotNull(client.grant()).also { saved ->
                assertTrue(saved.scopes.any { it.startsWith("chat.submit:") })
            }
        }
        stage("reopen_activity") {
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                stage("reopen_setup") { awaitFocusedCandidate(scenario,"com.aman.personalagent.candidate.v13"); setupScreen() }
                stage("reopen_pairing_panel") { showPairingPanel() }
                stage("reopen_refresh") {
                    scroll("companion-chat-refresh").assertIsEnabled()
                        .assertTextEquals("Refresh chat and progress").performClick()
                }
                stage("reopen_completed") { waitVisibleText("Laptop turn 1: completed") }
                stage("reopen_prompt") { waitVisibleText(text) }
                stage("reopen_response") { waitVisibleText(response) }
            }
        }
        // Dispose only this fresh test identity after the UI proved real signed refresh.
        stage("reopen_forget") { client.forget() }
        emit("fixture_background_ui_reopened" to "true","fixture_background_device" to grant.deviceId)
    }
}
