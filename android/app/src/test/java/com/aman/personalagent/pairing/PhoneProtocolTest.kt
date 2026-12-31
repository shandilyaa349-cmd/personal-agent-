package com.aman.personalagent.pairing

import org.junit.Assert.*
import org.junit.Test
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter

class PhoneProtocolTest {
    private val offer="a".repeat(32)
    private val fingerprint="b".repeat(64)
    private val cert="c".repeat(64)
    private val nonce=PhoneProtocol.encode(ByteArray(32))
    private val scopes=listOf("session.read:"+"d".repeat(32),"status.read")
    private val fixed=1800000000L

    @Test fun exactOwnerOfferSignedBytesAndPinBinding() {
        val bytes=PhoneProtocol.pairBytes(offer,fingerprint,scopes,fixed,nonce,cert)
        val expected="{\"certificate_sha256\":\"$cert\",\"endpoint\":\"https://127.0.0.1:18787\",\"expires\":$fixed,"+
            "\"fingerprint\":\"$fingerprint\",\"kind\":\"pair\",\"nonce\":\"$nonce\",\"offer_id\":\"$offer\","+
            "\"protocol\":\"personal-agent-phone/v1\",\"scopes\":[\""+scopes[0]+"\",\"status.read\"]}"
        assertEquals(expected,String(bytes,Charsets.US_ASCII))
        PhoneProtocol.verifyPair(bytes,offer,fingerprint,scopes,fixed,nonce,cert,fixed-120)
        assertTrue(runCatching{PhoneProtocol.verifyPair(bytes,offer,fingerprint,scopes,fixed,nonce,"e".repeat(64),fixed-120)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyPair(bytes,offer,fingerprint,scopes,fixed,nonce,cert,fixed)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyPair(bytes,offer,fingerprint,scopes.reversed(),fixed,nonce,cert,fixed-120)}.isFailure)
    }

    @Test fun signedChallengeIsBoundToExactResourceDeviceNonceAndPin() {
        val device="1".repeat(32)
        val challenge="2".repeat(32)
        val operation="job.read:"+"3".repeat(32)
        val bytes=PhoneProtocol.challengeBytes(device,challenge,operation,fixed,nonce,cert)
        PhoneProtocol.verifyChallenge(bytes,device,challenge,operation,fixed,nonce,cert,fixed-30)
        assertTrue(runCatching{PhoneProtocol.verifyChallenge(bytes,device,challenge,"status.read",fixed,nonce,cert,fixed-30)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyChallenge(bytes,device,"4".repeat(32),operation,fixed,nonce,cert,fixed-30)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyChallenge(bytes,device,challenge,operation,fixed,nonce,"d".repeat(64),fixed-30)}.isFailure)
        assertTrue(runCatching{PhoneProtocol.verifyChallenge(bytes,device,challenge,operation,fixed,nonce,cert,fixed-61)}.isFailure)
    }

    @Test fun noBroadOrMutationScopesAndStrictEncoding() {
        assertTrue(PhoneProtocol.scope("status.read"))
        assertTrue(PhoneProtocol.scope("notification.read:"+"a".repeat(32)))
        for (s in listOf("job.read","session.read:*","notification.read","mail.send","task.write","terminal","open_browser","status.read:all"))
            assertFalse(s,PhoneProtocol.scope(s))
        assertFalse(PhoneProtocol.scopes(listOf("status.read","status.read")))
        assertArrayEquals(ByteArray(32),PhoneProtocol.decode(nonce,32))
        assertTrue(runCatching{PhoneProtocol.decode(nonce+"=",32)}.isFailure)
    }

    @Test fun exactObjectiveAndArtifactScopesAreReadOnlyAndBoundToSignedClaims() {
        val objective="objective.read:"+"1".repeat(32)
        val artifact="artifact.read:"+"2".repeat(32)
        val allowed=listOf(artifact,objective)
        assertTrue(PhoneProtocol.scopes(allowed))
        for(s in listOf("objective.read","objective.read:*","objective.approve:"+"1".repeat(32),
                        "artifact.download:"+"2".repeat(32),"artifact.read:../file")) {
            assertFalse(s,PhoneProtocol.scope(s))
        }
        val bytes=PhoneProtocol.pairBytes(offer,fingerprint,allowed,fixed,nonce,cert)
        PhoneProtocol.verifyPair(bytes,offer,fingerprint,allowed,fixed,nonce,cert,fixed-120)
        assertTrue(runCatching {
            PhoneProtocol.verifyPair(bytes,offer,fingerprint,listOf(objective),fixed,nonce,cert,fixed-120)
        }.isFailure)
    }

    @Test fun backgroundChatRequiresExactGrantAndSignedDigest() {
        val sid="4".repeat(32)
        val submit="chat.submit:"+sid
        val read="session.read:"+sid
        val progress="chat_progress.read:"+sid
        val allowed=listOf(submit,read,progress).sorted()
        assertTrue(PhoneProtocol.grantScopes(allowed))
        assertFalse(PhoneProtocol.scope(submit))
        assertFalse(PhoneProtocol.grantScopes(listOf(submit,read).sorted()))
        assertFalse(PhoneProtocol.grantScopes(listOf(submit,read,"chat_progress.read:"+"5".repeat(32)).sorted()))
        assertFalse(PhoneProtocol.chatGrant("chat.submit:*"))
        val device="1".repeat(32)
        val challenge="2".repeat(32)
        val request="3".repeat(32)
        val digest=PhoneProtocol.sha256("Prepare a brief note".toByteArray(Charsets.UTF_8))
        val raw=PhoneProtocol.chatBytes(device,challenge,submit,request,digest,fixed,nonce,cert)
        val exact="{\"certificate_sha256\":\"$cert\",\"challenge_id\":\"$challenge\",\"content_sha256\":\"$digest\",\"device_id\":\"$device\",\"expires\":$fixed,\"kind\":\"chat-submit\",\"nonce\":\"$nonce\",\"protocol\":\"personal-agent-phone/v1\",\"request_id\":\"$request\",\"scope\":\"$submit\"}"
        assertEquals(exact,String(raw,Charsets.US_ASCII))
        PhoneProtocol.verifyChat(raw,device,challenge,submit,request,digest,fixed,nonce,cert,fixed-30)
        assertTrue(runCatching { PhoneProtocol.verifyChat(raw,device,challenge,submit,"9".repeat(32),digest,fixed,nonce,cert,fixed-30) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.verifyChat(raw,device,challenge,submit,request,"9".repeat(64),fixed,nonce,cert,fixed-30) }.isFailure)
        assertTrue(runCatching { PhoneProtocol.verifyChat(raw,device,challenge,submit,request,digest,fixed,nonce,cert,fixed) }.isFailure)
    }
    @Test fun localQrSyntheticRoundtripAndBounds() {
        val fixture="{\"protocol\":\"personal-agent-phone/v1\",\"fixture\":\"QR only\"}"
        val matrix=QRCodeWriter().encode(fixture,BarcodeFormat.QR_CODE,300,300)
        val pixels=IntArray(300*300){i->if(matrix[i%300,i/300]) 0xff000000.toInt() else 0xffffffff.toInt()}
        assertEquals(fixture,PhoneQrImport.decodePixels(300,300,pixels))
        assertTrue(runCatching { PhoneQrImport.decodePixels(1601,1,IntArray(1601)) }.isFailure)
    }
}
