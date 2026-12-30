package com.aman.personalagent.pairing

import org.junit.Assert.*
import org.junit.Test

class PhoneRemoteTaskTest {
    private val text="Synthetic Android encrypted memory"
    private val device="a".repeat(32)
    private val challenge="b".repeat(32)
    private val certificate="c".repeat(64)
    private val nonce=PhoneProtocol.encode(ByteArray(32))
    private val expires=1800000000L

    @Test fun exactOneUseGrantIsSeparateFromReadScopes() {
        val scope=PhoneProtocol.memoryScope(text)
        assertEquals("memory.submit:"+PhoneProtocol.sha256(text.toByteArray(Charsets.UTF_8)),scope)
        assertTrue(PhoneProtocol.memoryGrant(scope))
        assertFalse(PhoneProtocol.scope(scope))
        assertFalse(PhoneProtocol.reads(listOf(PhoneRead(scope,null))))
        assertTrue(PhoneProtocol.grantScopes(listOf(scope,"status.read")))
        assertFalse(PhoneProtocol.grantScopes(listOf(scope,PhoneProtocol.memoryScope("Second fixture")).sorted()))
        assertTrue(runCatching{PhoneProtocol.memoryScope("password 1234")}.isFailure)
        assertTrue(runCatching{PhoneProtocol.memoryScope("Leading space ")}.isFailure)
        assertNotEquals(scope,PhoneProtocol.memoryScope(text+" changed"))
    }

    @Test fun canonicalProofBindsExactGrantDeviceKindAndPin() {
        val scope=PhoneProtocol.memoryScope(text)
        val raw=PhoneProtocol.taskBytes("task-submit",device,challenge,scope,expires,nonce,certificate)
        val expected="{\"certificate_sha256\":\"$certificate\",\"challenge_id\":\"$challenge\",\"device_id\":\"$device\",\"expires\":$expires,\"kind\":\"task-submit\",\"nonce\":\"$nonce\",\"protocol\":\"personal-agent-phone/v1\",\"scope\":\"$scope\"}"
        assertEquals(expected,String(raw,Charsets.US_ASCII))
        PhoneProtocol.verifyTask(raw,"task-submit",device,challenge,scope,expires,nonce,certificate,expires-30)
        assertTrue(runCatching{PhoneProtocol.verifyTask(raw,"task-status",device,challenge,scope,expires,nonce,certificate,expires-30)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyTask(raw,"task-submit",device,challenge,PhoneProtocol.memoryScope("Other text"),expires,nonce,certificate,expires-30)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyTask(raw,"task-submit",device,challenge,scope,expires,nonce,certificate,expires)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyTask(raw,"task-submit",device,challenge,scope,expires,nonce,"d".repeat(64),expires-30)}.isFailure)
    }
}
