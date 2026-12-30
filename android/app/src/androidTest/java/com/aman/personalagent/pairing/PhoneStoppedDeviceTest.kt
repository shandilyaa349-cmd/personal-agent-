package com.aman.personalagent.pairing

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Never opens a network connection, reads phone notification content or grants any microphone access. */
@RunWith(AndroidJUnit4::class)
class PhoneStoppedDeviceTest {
    @Test fun stoppedClientRejectsBothSingleAndBatchReadsBeforeTransport() {
        val context=InstrumentationRegistry.getInstrumentation().targetContext
        val client=PhonePairingClient(context, stopped={true})
        val synthetic=PhoneGrant("a".repeat(32),"b".repeat(64),"c".repeat(64),listOf("status.read"))
        assertTrue(runCatching { client.snapshot(synthetic,"status.read") }.isFailure)
        assertTrue(runCatching { client.sync(synthetic,listOf("status.read"),emptyMap()) }.isFailure)
        client.cancel()
    }
}
