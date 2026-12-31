package com.aman.personalagent.pairing

import android.os.Build
import android.os.Bundle
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.json.JSONObject
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Two-stage disposable hosted emulator fixture. Never runs on a physical phone or default suite. */
@RunWith(AndroidJUnit4::class)
class RemoteTaskFixtureDeviceTest {
    private val alias="personal_agent_remote_fixture_v13"
    private val fixtureText="Synthetic Android emulator remote memory"

    private fun fixture() = InstrumentationRegistry.getInstrumentation().also { instrumentation ->
        val args=InstrumentationRegistry.getArguments()
        val emulator=Build.HARDWARE in setOf("ranchu","goldfish") ||
            Build.PRODUCT.startsWith("sdk_") || Build.FINGERPRINT.contains("generic")
        assumeTrue("Disposable explicitly marked remote-task CI emulator only",
            args.getString("personalAgentFixtureOnly")=="true" &&
            args.getString("remoteTaskFixtureOnly")=="true" && emulator &&
            instrumentation.targetContext.packageName=="com.aman.personalagent.candidate.v13")
    }

    @Test fun prepareIdentity() {
        val instrumentation=fixture()
        val identity=PhoneIdentity(alias)
        val public=identity.createOrGet()
        // Only public SPKI and digest cross adb stdout. The private key stays AndroidKeyStore.
        instrumentation.sendStatus(2,Bundle().apply {
            putString("fixture_public",public)
            putString("fixture_fingerprint",PhoneProtocol.sha256(PhoneProtocol.decode(public,200)))
        })
    }

    @Test fun submitAndReadOwnStatus() {
        val instrumentation=fixture()
        val args=InstrumentationRegistry.getArguments()
        val offer=String(PhoneProtocol.decode(requireNotNull(args.getString("fixtureOffer")),12000),Charsets.UTF_8)
        val independentPin=requireNotNull(args.getString("fixturePin"))
        val client=PhonePairingClient(instrumentation.targetContext,stopped={false},identity=PhoneIdentity(alias))
        try {
            val reviewed=client.prepareOffer(offer)
            assertEquals(independentPin,reviewed.certificate)
            val grant=client.enroll(reviewed,independentPin)
            val scope=PhoneProtocol.memoryScope(fixtureText)
            val objective=grant.scopes.single { it.startsWith("objective.read:") }
            val artifact=grant.scopes.single { it.startsWith("artifact.read:") }
            val reads=listOf(artifact,objective)
            assertEquals((reads+scope).sorted(),grant.scopes)
            val first=client.sync(grant,reads,emptyMap())
            assertEquals(reads.toSet(),first.keys)
            assertTrue(first.values.all { it.changed && it.snapshot!=null })
            val objectiveData=JSONObject(requireNotNull(first.getValue(objective).snapshot))
            assertEquals("completed",objectiveData.getString("status"))
            assertEquals(1,objectiveData.getJSONObject("progress").getInt("completed"))
            assertEquals(setOf("id","status","updated_at","progress"),objectiveData.keys().asSequence().toSet())
            val artifactData=JSONObject(requireNotNull(first.getValue(artifact).snapshot))
            assertEquals("registered",artifactData.getString("status"))
            assertTrue(artifactData.getLong("size")>0)
            assertEquals(setOf("id","status","mime_type","size","created_at"),artifactData.keys().asSequence().toSet())
            val next=client.sync(grant,reads,first)
            assertTrue(next.values.all { !it.changed && it.snapshot!=null })
            assertEquals(first.mapValues{it.value.cursor},next.mapValues{it.value.cursor})
            assertTrue(runCatching {client.sync(grant,listOf("objective.read:"+"0".repeat(32)),emptyMap())}.isFailure)
            assertFalse(client.memoryStatus(grant,scope).submitted)
            val receipt=client.submitMemory(grant,fixtureText)
            assertTrue(receipt.submitted)
            assertTrue(receipt.verified)
            assertEquals("completed",receipt.status)
            assertEquals(receipt,client.memoryStatus(grant,scope))
            assertTrue(runCatching{client.submitMemory(grant,fixtureText)}.isFailure)
            assertTrue(runCatching{client.submitMemory(grant,"Changed fixture")}.isFailure)
            instrumentation.sendStatus(2,Bundle().apply {
                putString("fixture_receipt_task_id",receipt.taskId)
                putString("fixture_receipt_scope",receipt.scope)
                putString("fixture_receipt_verified",receipt.verified.toString())
                putString("fixture_objective_id",objectiveData.getString("id"))
                putString("fixture_artifact_id",artifactData.getString("id"))
                putString("fixture_delta_unchanged","true")
            })
        } finally { client.forget() }
    }
}
