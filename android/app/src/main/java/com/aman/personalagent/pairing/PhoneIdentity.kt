package com.aman.personalagent.pairing

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** No private material leaves AndroidKeyStore. Hardware-backed storage is device-dependent. */
internal class PhoneIdentity(private val alias: String = "personal_agent_phone_p256_v1") {
    private fun store(): KeyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    @Synchronized fun createOrGet(): String {
        val previous = store()
        if (!previous.containsAlias(alias)) {
            val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,"AndroidKeyStore")
            generator.initialize(KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setUserAuthenticationRequired(false)
                .build())
            generator.generateKeyPair()
        }
        return requireNotNull(publicKey())
    }

    @Synchronized fun publicKey(): String? {
        val keystore = store()
        val entry = keystore.getEntry(alias,null) as? KeyStore.PrivateKeyEntry ?: return null
        require(entry.privateKey.algorithm == "EC" && entry.privateKey.encoded == null)
        val pub = entry.certificate.publicKey as java.security.interfaces.ECPublicKey
        require(pub.params.curve.field.fieldSize == 256)
        return PhoneProtocol.encode(pub.encoded)
    }

    @Synchronized fun sign(message: ByteArray, expectedFingerprint: String): String {
        require(message.size in 1..4096)
        val key = store().getEntry(alias,null) as? KeyStore.PrivateKeyEntry
            ?: error("Phone identity unavailable")
        require(key.privateKey.encoded == null && key.privateKey.algorithm == "EC")
        require(PhoneProtocol.sha256(key.certificate.publicKey.encoded) == expectedFingerprint)
        val signature = Signature.getInstance("SHA256withECDSA")
        signature.initSign(key.privateKey)
        signature.update(message)
        return PhoneProtocol.encode(signature.sign())
    }

    @Synchronized fun remove() {
        val keystore = store()
        if (keystore.containsAlias(alias)) keystore.deleteEntry(alias)
    }
}
