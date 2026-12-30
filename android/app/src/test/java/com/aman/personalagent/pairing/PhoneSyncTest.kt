package com.aman.personalagent.pairing

import org.junit.Assert.*
import org.junit.Test

class PhoneSyncTest {
    private val device="a".repeat(32)
    private val challenge="b".repeat(32)
    private val cert="c".repeat(64)
    private val nonce=PhoneProtocol.encode(ByteArray(32))
    private val expiry=1800000000L
    private val job="job.read:"+"d".repeat(32)
    private val oldCursor="e".repeat(64)
    private val newCursor="f".repeat(64)
    private val reads=listOf(PhoneRead(job,null),PhoneRead("status.read",oldCursor))

    @Test fun exactSignedBatchCanonicalAndCursorBound() {
        val bytes=PhoneProtocol.syncBytes(device,challenge,reads,expiry,nonce,cert)
        val expected="{\"certificate_sha256\":\"$cert\",\"challenge_id\":\"$challenge\",\"device_id\":\"$device\",\"expires\":$expiry,"+
            "\"kind\":\"sync\",\"nonce\":\"$nonce\",\"protocol\":\"personal-agent-phone/v1\",\"reads\":["+
            "{\"cursor\":null,\"operation\":\"$job\"},{\"cursor\":\"$oldCursor\",\"operation\":\"status.read\"}]}"
        assertEquals(expected,String(bytes,Charsets.US_ASCII))
        PhoneProtocol.verifySync(bytes,device,challenge,reads,expiry,nonce,cert,expiry-30)
        assertTrue(runCatching { PhoneProtocol.verifySync(bytes,device,challenge,reads.map { it.copy(cursor=null) },expiry,nonce,cert,expiry-30) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.verifySync(bytes,device,challenge,reads.reversed(),expiry,nonce,cert,expiry-30) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.verifySync(bytes,device,challenge,reads,expiry,nonce,cert,expiry) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.verifySync(bytes,device,challenge,reads,expiry,nonce,newCursor,expiry-30) }.isFailure)
    }

    @Test fun strictResourceScopeAndBatchLimits() {
        assertTrue(PhoneProtocol.reads(reads))
        assertFalse(PhoneProtocol.reads(emptyList()))
        assertFalse(PhoneProtocol.reads(listOf(PhoneRead("notification.read",null))))
        assertFalse(PhoneProtocol.reads(listOf(PhoneRead(job,"invalid"))))
        assertFalse(PhoneProtocol.reads(listOf(PhoneRead(job,null),PhoneRead(job,null))))
        assertFalse(PhoneProtocol.reads((1..6).map { PhoneRead("job.read:"+it.toString().repeat(32),null) }))
    }

    @Test fun entireBatchValidatedBeforeMergingAndReusingExactPrior() {
        val prior=mapOf("status.read" to PhoneSyncItem("status.read",oldCursor,true,"prior scoped content"))
        val valid=listOf(PhoneSyncItem(job,newCursor,true,"new job metadata"),PhoneSyncItem("status.read",oldCursor,false,null))
        val merged=PhoneProtocol.mergeSync(reads,valid,prior)
        assertEquals("new job metadata",merged[job]?.snapshot)
        assertEquals("prior scoped content",merged["status.read"]?.snapshot)
        assertFalse(requireNotNull(merged["status.read"]).changed)
        assertEquals(setOf("status.read"),prior.keys) // no partial mutation of old state
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,valid.reversed(),prior) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,valid.dropLast(1),prior) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,valid,emptyMap()) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,valid.map { it.copy(snapshot="unexpected content") },prior) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,valid.map { it.copy(cursor=newCursor) },prior) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.mergeSync(reads,listOf(valid[0],valid[1].copy(changed=true,snapshot="fake")),prior) }.isFailure)
    }
}
