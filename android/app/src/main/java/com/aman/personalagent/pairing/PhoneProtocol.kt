package com.aman.personalagent.pairing

import java.security.MessageDigest
import java.util.Base64

/** Protocol validation independent of Android/UI. No user-defined destinations or operations. */
internal object PhoneProtocol {
    const val NAME = "personal-agent-phone/v1"
    const val ENDPOINT = "https://127.0.0.1:18787"
    private val hex32 = Regex("[0-9a-f]{32}")
    private val hex64 = Regex("[0-9a-f]{64}")
    private val resource = Regex("(session|job|notification)\\.read:[0-9a-f]{32}")

    fun id(value: String): Boolean = hex32.matches(value)
    fun fingerprint(value: String): Boolean = hex64.matches(value)
    fun scope(value: String): Boolean = value == "status.read" || resource.matches(value)
    fun scopes(value: List<String>): Boolean =
        value.size in 1..5 && value == value.distinct().sorted() && value.all(::scope)

    fun encode(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    fun decode(value: String, max: Int): ByteArray {
        require(value.length <= max * 2 && Regex("[A-Za-z0-9_-]+").matches(value))
        val bytes = Base64.getUrlDecoder().decode(value)
        require(bytes.isNotEmpty() && bytes.size <= max && encode(bytes) == value)
        return bytes
    }
    fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }

    fun validExpiry(expires: Long, now: Long, maximum: Long): Boolean =
        expires > now && expires - now <= maximum

    private fun nonce(value: String): Boolean = runCatching { decode(value,32).size == 32 }.getOrDefault(false)

    fun pairBytes(offerId: String, fingerprint: String, scopes: List<String>, expires: Long, nonce: String, certificate: String): ByteArray {
        require(id(offerId) && this.fingerprint(fingerprint) && this.scopes(scopes) && this.nonce(nonce) && this.fingerprint(certificate) && expires > 0)
        val allowed = scopes.joinToString(",") { "\"$it\"" }
        return ("{\"certificate_sha256\":\"$certificate\",\"endpoint\":\"$ENDPOINT\",\"expires\":$expires," +
            "\"fingerprint\":\"$fingerprint\",\"kind\":\"pair\"," +
            "\"nonce\":\"$nonce\",\"offer_id\":\"$offerId\",\"protocol\":\"$NAME\",\"scopes\":[$allowed]}").toByteArray(Charsets.US_ASCII)
    }

    fun challengeBytes(device: String, challenge: String, operation: String, expires: Long, nonce: String, certificate: String): ByteArray {
        require(id(device) && id(challenge) && scope(operation) && this.nonce(nonce) && fingerprint(certificate) && expires > 0)
        return ("{\"certificate_sha256\":\"$certificate\",\"challenge_id\":\"$challenge\",\"device_id\":\"$device\",\"expires\":$expires," +
            "\"kind\":\"request\",\"nonce\":\"$nonce\",\"operation\":\"$operation\",\"protocol\":\"$NAME\"}").toByteArray(Charsets.US_ASCII)
    }

    fun verifyPair(raw: ByteArray, offerId: String, fingerprint: String, scopes: List<String>,
                   expires: Long, nonce: String, certificate: String, current: Long) {
        require(validExpiry(expires,current,180) && raw.contentEquals(pairBytes(offerId,fingerprint,scopes,expires,nonce,certificate)))
    }

    fun verifyChallenge(raw: ByteArray, device: String, challenge: String, operation: String,
                        expires: Long, nonce: String, certificate: String, current: Long) {
        require(validExpiry(expires,current,60) && raw.contentEquals(challengeBytes(device,challenge,operation,expires,nonce,certificate)))
    }
}
