package com.aman.personalagent.pairing

import org.junit.Assert.*
import org.junit.Test
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate

/** Public synthetic certificate fixtures (no test private keys retained). No network. */
class PinnedPhoneTrustTest {
    private fun cert(name: String): X509Certificate =
        requireNotNull(javaClass.classLoader?.getResourceAsStream(name)).use {
            CertificateFactory.getInstance("X.509").generateCertificate(it) as X509Certificate
        }

    @Test fun exactKnownLeafAndLoopbackIpOnly() {
        val valid=cert("phone_tls_valid.pem")
        val pin=PhoneProtocol.sha256(valid.encoded)
        PinnedPhoneTrust(pin).checkServerTrusted(arrayOf(valid),"ECDHE_ECDSA")
        assertTrue(runCatching { PinnedPhoneTrust("f".repeat(64)).checkServerTrusted(arrayOf(valid),"ECDHE_ECDSA") }.isFailure)
        val wrong=cert("phone_tls_wrong_ip.pem")
        assertTrue(runCatching { PinnedPhoneTrust(PhoneProtocol.sha256(wrong.encoded))
            .checkServerTrusted(arrayOf(wrong),"ECDHE_ECDSA") }.isFailure)
        val expired=cert("phone_tls_expired.pem")
        assertTrue(runCatching { PinnedPhoneTrust(PhoneProtocol.sha256(expired.encoded))
            .checkServerTrusted(arrayOf(expired),"ECDHE_ECDSA") }.isFailure)
        assertTrue(runCatching { PinnedPhoneTrust(pin).checkServerTrusted(arrayOf(valid,wrong),"ECDHE_ECDSA") }.isFailure)
        assertTrue(runCatching { PinnedPhoneTrust(pin).checkClientTrusted(arrayOf(valid),"EC") }.isFailure)
    }
}
