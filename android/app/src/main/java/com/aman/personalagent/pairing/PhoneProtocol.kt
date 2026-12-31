package com.aman.personalagent.pairing

import java.security.MessageDigest
import java.util.Base64
import com.aman.personalagent.ai.DraftAssistant

internal data class PhoneRead(val operation: String, val cursor: String?)
internal data class PhoneSyncItem(val operation: String, val cursor: String, val changed: Boolean, val snapshot: String?)

/** Protocol validation independent of Android/UI. No user-defined destinations or operations. */
internal object PhoneProtocol {
    const val NAME = "personal-agent-phone/v1"
    const val ENDPOINT = "https://127.0.0.1:18787"
    private val hex32 = Regex("[0-9a-f]{32}")
    private val hex64 = Regex("[0-9a-f]{64}")
    private val resource = Regex("(session|job|notification|objective|artifact|chat_progress)\\.read:[0-9a-f]{32}")

    fun id(value: String): Boolean = hex32.matches(value)
    fun fingerprint(value: String): Boolean = hex64.matches(value)
    fun scope(value: String): Boolean = value == "status.read" || resource.matches(value)
    fun scopes(value: List<String>): Boolean =
        value.size in 1..5 && value == value.distinct().sorted() && value.all(::scope)

    fun memoryGrant(value: String): Boolean = value.startsWith("memory.submit:") &&
        fingerprint(value.removePrefix("memory.submit:"))
    fun chatGrant(value: String): Boolean = value.startsWith("chat.submit:") && id(value.removePrefix("chat.submit:"))
    fun grantScopes(value: List<String>): Boolean =
        value.size in 1..5 && value == value.distinct().sorted() &&
            value.all { scope(it) || memoryGrant(it) || chatGrant(it) } && value.count(::memoryGrant)<=1 && value.count(::chatGrant)<=1 &&
            value.filter(::chatGrant).all { "session.read:"+it.substringAfter(':') in value && "chat_progress.read:"+it.substringAfter(':') in value }
    fun memoryScope(text: String): String {
        require(text.length in 1..500 && text==text.trim() &&
            text.none { it.isISOControl() || it in '\u202A'..'\u202E' || it in '\u2066'..'\u2069' } &&
            !DraftAssistant.isSensitive(text))
        return "memory.submit:"+sha256(text.toByteArray(Charsets.UTF_8))
    }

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
        require(id(offerId) && this.fingerprint(fingerprint) && this.grantScopes(scopes) && this.nonce(nonce) && this.fingerprint(certificate) && expires > 0)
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

    fun reads(value: List<PhoneRead>): Boolean =
        scopes(value.map { it.operation }) && value.all { it.cursor == null || fingerprint(it.cursor) }

    fun syncBytes(device: String, challenge: String, reads: List<PhoneRead>, expires: Long, nonce: String, certificate: String): ByteArray {
        require(id(device) && id(challenge) && this.reads(reads) && this.nonce(nonce) && fingerprint(certificate) && expires > 0)
        val entries = reads.joinToString(",") {
            val cursor = it.cursor?.let { value -> "\"$value\"" } ?: "null"
            "{\"cursor\":$cursor,\"operation\":\"${it.operation}\"}"
        }
        return ("{\"certificate_sha256\":\"$certificate\",\"challenge_id\":\"$challenge\",\"device_id\":\"$device\",\"expires\":$expires," +
            "\"kind\":\"sync\",\"nonce\":\"$nonce\",\"protocol\":\"$NAME\",\"reads\":[$entries]}").toByteArray(Charsets.US_ASCII)
    }

    fun taskBytes(kind: String,device: String,challenge: String,scope: String,expires: Long,nonce: String,certificate: String): ByteArray {
        require(kind in listOf("task-submit","task-status") && id(device) && id(challenge) && memoryGrant(scope) &&
            this.nonce(nonce) && fingerprint(certificate) && expires>0)
        return ("{\"certificate_sha256\":\"$certificate\",\"challenge_id\":\"$challenge\",\"device_id\":\"$device\",\"expires\":$expires," +
            "\"kind\":\"$kind\",\"nonce\":\"$nonce\",\"protocol\":\"$NAME\",\"scope\":\"$scope\"}").toByteArray(Charsets.US_ASCII)
    }

    fun chatBytes(device:String,challenge:String,scope:String,request:String,digest:String,expires:Long,nonce:String,certificate:String):ByteArray {
        require(id(device)&&id(challenge)&&chatGrant(scope)&&id(request)&&fingerprint(digest)&&this.nonce(nonce)&&fingerprint(certificate)&&expires>0)
        return ("{\"certificate_sha256\":\"$certificate\",\"challenge_id\":\"$challenge\",\"content_sha256\":\"$digest\",\"device_id\":\"$device\",\"expires\":$expires,"+
            "\"kind\":\"chat-submit\",\"nonce\":\"$nonce\",\"protocol\":\"$NAME\",\"request_id\":\"$request\",\"scope\":\"$scope\"}").toByteArray(Charsets.US_ASCII)
    }
    fun verifyChat(raw:ByteArray,device:String,challenge:String,scope:String,request:String,digest:String,expires:Long,nonce:String,certificate:String,current:Long) {
        require(validExpiry(expires,current,60)&&raw.contentEquals(chatBytes(device,challenge,scope,request,digest,expires,nonce,certificate)))
    }

    fun verifyTask(raw: ByteArray,kind: String,device: String,challenge: String,scope: String,
                   expires: Long,nonce: String,certificate: String,current: Long) {
        require(validExpiry(expires,current,60) && raw.contentEquals(taskBytes(kind,device,challenge,scope,expires,nonce,certificate)))
    }

    fun verifySync(raw: ByteArray, device: String, challenge: String, reads: List<PhoneRead>,
                   expires: Long, nonce: String, certificate: String, current: Long) {
        require(validExpiry(expires,current,60) && raw.contentEquals(syncBytes(device,challenge,reads,expires,nonce,certificate)))
    }

    /** No cursor advancement or stale-content reuse unless the whole exact batch validates. */
    fun mergeSync(reads: List<PhoneRead>, returned: List<PhoneSyncItem>, retained: Map<String,PhoneSyncItem>): Map<String,PhoneSyncItem> {
        require(this.reads(reads) && returned.map { it.operation } == reads.map { it.operation })
        return reads.zip(returned).associate { (read,item) ->
            require(fingerprint(item.cursor))
            if (item.changed) {
                require(item.snapshot != null && read.cursor != item.cursor)
                item.operation to item
            } else {
                val previous = requireNotNull(retained[item.operation])
                require(read.cursor != null && item.cursor == read.cursor && previous.cursor == read.cursor &&
                    previous.snapshot != null && item.snapshot == null)
                item.operation to item.copy(snapshot=previous.snapshot)
            }
        }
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
