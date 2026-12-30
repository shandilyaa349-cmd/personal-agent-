package com.aman.personalagent.pairing

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.security.KeyFactory
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.UUID

/** Requires an authorized Android device; no network, owner credentials or real messages. */
@RunWith(AndroidJUnit4::class)
class PhoneIdentityDeviceTest {
    @Test fun androidKeystoreIdentitySignsWithoutExportAndCanBeRemoved() {
        val identity=PhoneIdentity("personal_agent_fixture_"+UUID.randomUUID())
        try {
            val pub=identity.createOrGet()
            val encoded=PhoneProtocol.decode(pub,200)
            val fingerprint=PhoneProtocol.sha256(encoded)
            assertEquals(pub,identity.publicKey())
            val message="Synthetic pairing proof".toByteArray()
            val derSignature=PhoneProtocol.decode(identity.sign(message,fingerprint),100)
            val verifying=Signature.getInstance("SHA256withECDSA")
            verifying.initVerify(KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(encoded)))
            verifying.update(message)
            assertTrue(verifying.verify(derSignature))
            assertTrue(runCatching{identity.sign(message,"f".repeat(64))}.isFailure)
            identity.remove()
            assertNull(identity.publicKey())
        } finally { identity.remove() }
    }
}
