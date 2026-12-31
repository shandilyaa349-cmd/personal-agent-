package com.aman.personalagent.pairing

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import javax.net.ssl.HttpsURLConnection
import java.util.concurrent.CancellationException

internal data class PhoneOffer(
    val offerId: String, val fingerprint: String, val certificate: String,
    val scopes: List<String>, val expires: Long, val message: ByteArray, val nonce: String
)
internal data class PhoneTaskReceipt(val scope: String,val submitted: Boolean,val taskId: String?,val status: String?,val verified: Boolean)
internal data class PhoneGrant(
    val deviceId: String, val fingerprint: String, val certificate: String, val scopes: List<String>
)

/** Explicit foreground reads only. Grant metadata private; snapshots and offers memory-only. */
internal class PhonePairingClient(
    context: Context,
    private val stopped: () -> Boolean,
    private val identity: PhoneIdentity = PhoneIdentity()
) {
    private val prefs = context.applicationContext.getSharedPreferences("phone_pairing_v1",Context.MODE_PRIVATE)
    private val lock = Any()
    private var generation = 0L
    private var active: HttpsURLConnection? = null
    private fun now(): Long = System.currentTimeMillis()/1000L

    fun createIdentity(): String { require(!stopped()); return identity.createOrGet() }
    fun publicKey(): String? = identity.publicKey()
    fun fingerprint(public: String) = PhoneProtocol.sha256(PhoneProtocol.decode(public,200))

    private fun start(): Long {
        val (ticket,previous) = synchronized(lock) {
            require(!stopped()) { "Phone requests are paused." }
            generation++
            val old=active
            active=null
            generation to old
        }
        previous?.disconnect()
        return ticket
    }
    private fun checkpoint(ticket: Long) = synchronized(lock) {
        if (ticket != generation || stopped()) throw CancellationException("Phone operation cancelled.")
    }
    fun cancel() {
        val previous = synchronized(lock) {
            generation++
            val old=active
            active=null
            old
        }
        // Invalidate synchronously, then close the socket without blocking Android UI.
        if (previous != null) Thread({ runCatching { previous.disconnect() } },"phone-pairing-cancel").apply { isDaemon=true }.start()
    }
    private fun post(route: PinnedLoopback.Route, pin: String, body: JSONObject, ticket: Long): JSONObject =
        PinnedLoopback.post(route,pin,body,
            register={ c -> synchronized(lock) { checkpoint(ticket); active=c } },
            unregister={ c -> synchronized(lock) { if (active === c) active=null } },
            checkpoint={ checkpoint(ticket) })

    private fun list(array: JSONArray): List<String> = (0 until array.length()).map { array.getString(it) }

    fun prepareOffer(value: String): PhoneOffer {
        require(value.length in 1..12000)
        val json = JSONObject(value)
        val fields = setOf("protocol","endpoint","certificate_sha256","offer_id","fingerprint","scopes","expires_at","message")
        require(json.keys().asSequence().toSet() == fields)
        require(json.getString("protocol") == PhoneProtocol.NAME && json.getString("endpoint") == PhoneProtocol.ENDPOINT)
        val id = json.getString("offer_id")
        val expected = json.getString("fingerprint")
        val pin = json.getString("certificate_sha256")
        val allowed = list(json.getJSONArray("scopes"))
        val expires = json.getLong("expires_at")
        val message = PhoneProtocol.decode(json.getString("message"),4096)
        val claims = JSONObject(String(message,Charsets.US_ASCII))
        val nonce = claims.getString("nonce")
        require(expected == fingerprint(requireNotNull(identity.publicKey())))
        PhoneProtocol.verifyPair(message,id,expected,allowed,expires,nonce,pin,now())
        return PhoneOffer(id,expected,pin,allowed,expires,message,nonce)
    }

    fun enroll(offer: PhoneOffer, comparedPin: String): PhoneGrant {
        val ticket = start()
        require(comparedPin.trim() == offer.certificate)
        require(fingerprint(requireNotNull(identity.publicKey())) == offer.fingerprint)
        PhoneProtocol.verifyPair(offer.message,offer.offerId,offer.fingerprint,offer.scopes,
            offer.expires,offer.nonce,offer.certificate,now())
        checkpoint(ticket)
        val signature = identity.sign(offer.message,offer.fingerprint)
        val result = post(PinnedLoopback.Route.PAIR,offer.certificate,JSONObject()
            .put("offer_id",offer.offerId).put("signature",signature),ticket)
        val id = result.getString("device_id")
        val actual = result.getString("fingerprint")
        val scopes = list(result.getJSONArray("scopes"))
        require(PhoneProtocol.id(id) && actual == offer.fingerprint && scopes == offer.scopes && !result.getBoolean("revoked"))
        val grant = PhoneGrant(id,actual,offer.certificate,scopes)
        synchronized(lock) {
            checkpoint(ticket)
            require(prefs.edit().putString("device_id",id).putString("fingerprint",actual)
                .putString("certificate",offer.certificate).putString("scopes",JSONArray(scopes).toString()).commit())
        }
        return grant
    }

    fun grant(): PhoneGrant? = runCatching {
        val id = prefs.getString("device_id",null) ?: return null
        val fingerprint = requireNotNull(prefs.getString("fingerprint",null))
        val cert = requireNotNull(prefs.getString("certificate",null))
        val scopes = list(JSONArray(requireNotNull(prefs.getString("scopes",null))))
        require(PhoneProtocol.id(id) && PhoneProtocol.fingerprint(cert) && PhoneProtocol.grantScopes(scopes))
        require(this.fingerprint(requireNotNull(identity.publicKey())) == fingerprint)
        PhoneGrant(id,fingerprint,cert,scopes)
    }.getOrNull()

    fun snapshot(grant: PhoneGrant, operation: String): String {
        val ticket = start()
        require(grant == this.grant() && PhoneProtocol.scope(operation) && operation in grant.scopes)
        val challenge = post(PinnedLoopback.Route.CHALLENGE,grant.certificate,JSONObject()
            .put("device_id",grant.deviceId).put("operation",operation),ticket)
        val id = challenge.getString("challenge_id")
        val expires = challenge.getLong("expires_at")
        val raw = PhoneProtocol.decode(challenge.getString("message"),4096)
        val claims = JSONObject(String(raw,Charsets.US_ASCII))
        require(challenge.getString("operation") == operation)
        PhoneProtocol.verifyChallenge(raw,grant.deviceId,id,operation,expires,claims.getString("nonce"),
            grant.certificate,now())
        checkpoint(ticket)
        val proof = identity.sign(raw,grant.fingerprint)
        val result = post(PinnedLoopback.Route.EXECUTE,grant.certificate,JSONObject()
            .put("device_id",grant.deviceId).put("challenge_id",id).put("signature",proof),ticket)
        require(result.getString("operation") == operation)
        val data = result.getJSONObject("result")
        validateSnapshot(operation,data)
        checkpoint(ticket)
        return data.toString(2)
    }

    private fun validateSnapshot(operation: String, data: JSONObject) {
        if (operation == "status.read") {
            require(data.keys().asSequence().toSet() == setOf("status","transport") && data.getString("status")=="ok" && data.getString("transport")=="private-loopback-tls")
        } else {
            val resourceId = operation.substringAfter(':')
            val unavailable = data.keys().asSequence().toSet() == setOf("status") &&
                data.getString("status")=="resource_unavailable"
            if (!unavailable) require(data.getString("id") == resourceId)
            if (operation.startsWith("job.read:")) require(unavailable ||
                data.keys().asSequence().toSet() == setOf("id","kind","status","created_at","due_at"))
            if (operation.startsWith("notification.read:")) require(unavailable ||
                data.keys().asSequence().toSet() == setOf("id","kind","created_at"))
            if (operation.startsWith("objective.read:") && !unavailable) {
                require(data.keys().asSequence().toSet()==setOf("id","status","updated_at","progress"))
                require(data.getString("status") in setOf("awaiting_approval","approved","running","paused","completed","failed","cancelled"))
                require(data.getDouble("updated_at").isFinite() && data.getDouble("updated_at")>=0)
                val progress=data.getJSONObject("progress")
                require(progress.keys().asSequence().toSet()==setOf("total","completed","failed"))
                val total=progress.getInt("total")
                val completed=progress.getInt("completed")
                val failed=progress.getInt("failed")
                require(total in 1..15 && completed in 0..total && failed in 0..total && completed+failed<=total)
            }
            if (operation.startsWith("artifact.read:") && !unavailable) {
                require(data.keys().asSequence().toSet()==setOf("id","status","mime_type","size","created_at"))
                require(data.getString("status")=="registered" && data.getLong("size")>=0)
                require(data.getString("mime_type").length in 1..200 && data.getString("created_at").length in 1..100)
            }
            if (operation.startsWith("chat_progress.read:") && !unavailable) {
                require(data.keys().asSequence().toSet()==setOf("id","jobs","job_limit")&&data.getInt("job_limit")==20)
                val jobs=data.getJSONArray("jobs");require(jobs.length()<=20)
                for(i in 0 until jobs.length()) {
                    val job=jobs.getJSONObject(i)
                    require(job.keys().asSequence().toSet()==setOf("request_id","session_id","message_id","state","created_at","updated_at"))
                    require(job.getString("session_id")==resourceId&&PhoneProtocol.id(job.getString("request_id"))&&PhoneProtocol.id(job.getString("message_id")))
                    require(job.getString("state") in setOf("queued","running","completed","model_unavailable","resource_deferred","cancelled","interrupted","invalid_response","resource_unavailable"))
                    require(job.getDouble("created_at").isFinite()&&job.getDouble("updated_at").isFinite())
                }
            }
            if (operation.startsWith("session.read:") && !unavailable) {
                require(data.keys().asSequence().toSet() == setOf("id","title","archived","created_at","updated_at","messages","message_limit"))
                val messages=data.getJSONArray("messages")
                require(data.getInt("message_limit")==20 && messages.length()<=20)
                for (i in 0 until messages.length()) require(messages.getJSONObject(i).keys().asSequence().toSet() == setOf("id","role","text","created_at","status"))
            }
        }
    }

    fun submitChat(grant:PhoneGrant,operation:String,text:String,requestId:String):String {
        val ticket=start()
        require(grant==this.grant()&&PhoneProtocol.chatGrant(operation)&&operation in grant.scopes&&PhoneProtocol.id(requestId))
        require(text.length in 1..500&&text==text.trim()&&text.none { it.isISOControl() }&&!com.aman.personalagent.ai.DraftAssistant.isSensitive(text))
        val sid=operation.substringAfter(':')
        require("session.read:"+sid in grant.scopes&&"chat_progress.read:"+sid in grant.scopes)
        val digest=PhoneProtocol.sha256(text.toByteArray(Charsets.UTF_8))
        val challenge=post(PinnedLoopback.Route.CHAT_CHALLENGE,grant.certificate,JSONObject().put("device_id",grant.deviceId).put("scope",operation).put("request_id",requestId).put("text",text),ticket)
        require(challenge.keys().asSequence().toSet()==setOf("challenge_id","scope","request_id","content_sha256","message","expires_at"))
        require(challenge.getString("scope")==operation&&challenge.getString("request_id")==requestId&&challenge.getString("content_sha256")==digest)
        val cid=challenge.getString("challenge_id")
        val raw=PhoneProtocol.decode(challenge.getString("message"),4096)
        val claims=JSONObject(String(raw,Charsets.US_ASCII))
        PhoneProtocol.verifyChat(raw,grant.deviceId,cid,operation,requestId,digest,challenge.getLong("expires_at"),claims.getString("nonce"),grant.certificate,now())
        checkpoint(ticket)
        val signature=identity.sign(raw,grant.fingerprint)
        val result=post(PinnedLoopback.Route.CHAT_EXECUTE,grant.certificate,JSONObject().put("device_id",grant.deviceId).put("challenge_id",cid).put("signature",signature).put("text",text),ticket)
        require(result.keys().asSequence().toSet()==setOf("request_id","session_id","message_id","state","created_at","updated_at"))
        require(result.getString("session_id")==sid&&result.getString("request_id")==requestId&&PhoneProtocol.id(result.getString("message_id")))
        require(result.getString("state") in setOf("queued","running","completed","model_unavailable","resource_deferred","cancelled","interrupted","invalid_response","resource_unavailable"))
        checkpoint(ticket)
        return result.getString("state")
    }

    private fun encodeReads(reads: List<PhoneRead>): JSONArray = JSONArray().apply {
        reads.forEach { put(JSONObject().put("operation",it.operation).put("cursor",it.cursor ?: JSONObject.NULL)) }
    }
    private fun parseReads(array: JSONArray): List<PhoneRead> = (0 until array.length()).map { i ->
        val item=array.getJSONObject(i)
        require(item.keys().asSequence().toSet() == setOf("operation","cursor"))
        PhoneRead(item.getString("operation"),if(item.isNull("cursor")) null else item.getString("cursor"))
    }

    /** One explicit batch over the exact selected operations, never a feed/poller.
     * The caller owns the transient prior snapshots and must clear them on interruption.
     */
    fun sync(grant: PhoneGrant, operations: List<String>, retained: Map<String,PhoneSyncItem>): Map<String,PhoneSyncItem> {
        val ticket=start()
        require(grant == this.grant() && PhoneProtocol.scopes(operations) && operations.all { it in grant.scopes })
        val reads=operations.map { operation -> PhoneRead(operation,retained[operation]?.cursor) }
        require(PhoneProtocol.reads(reads))
        val challenge=post(PinnedLoopback.Route.SYNC_CHALLENGE,grant.certificate,JSONObject()
            .put("device_id",grant.deviceId).put("reads",encodeReads(reads)),ticket)
        require(challenge.keys().asSequence().toSet() == setOf("challenge_id","reads","message","expires_at"))
        require(parseReads(challenge.getJSONArray("reads")) == reads)
        val id=challenge.getString("challenge_id")
        val expires=challenge.getLong("expires_at")
        val raw=PhoneProtocol.decode(challenge.getString("message"),4096)
        val claims=JSONObject(String(raw,Charsets.US_ASCII))
        PhoneProtocol.verifySync(raw,grant.deviceId,id,reads,expires,claims.getString("nonce"),grant.certificate,now())
        checkpoint(ticket)
        val signature=identity.sign(raw,grant.fingerprint)
        val result=post(PinnedLoopback.Route.SYNC_EXECUTE,grant.certificate,JSONObject()
            .put("device_id",grant.deviceId).put("challenge_id",id).put("signature",signature),ticket)
        require(result.keys().asSequence().toSet() == setOf("results","sync") && result.get("sync")==true)
        val items=result.getJSONArray("results")
        require(items.length() == reads.size)
        val returned=(0 until items.length()).map { i ->
            val row=items.getJSONObject(i)
            require(row.keys().asSequence().toSet() == setOf("operation","cursor","changed","result"))
            val operation=row.getString("operation")
            require(operation==reads[i].operation)
            val changed=row.get("changed") as? Boolean ?: error("Invalid changed flag")
            val data=if(changed) row.getJSONObject("result").also { validateSnapshot(operation,it) }.toString(2)
                else { require(row.isNull("result"));null }
            PhoneSyncItem(operation,row.getString("cursor"),changed,data)
        }
        val merged=PhoneProtocol.mergeSync(reads,returned,retained)
        checkpoint(ticket)
        return merged
    }

    /** Exact owner-approved text only, as literal encrypted memory. No arbitrary task/tool. */
    fun submitMemory(grant: PhoneGrant,text: String): PhoneTaskReceipt {
        val scope=PhoneProtocol.memoryScope(text)
        return remoteTask(grant,scope,text)
    }

    /** A fresh signed proof retrieves only the receipt for this own device and digest grant.
     * Query status after an interrupted submit instead of automatically retrying it.
     */
    fun memoryStatus(grant: PhoneGrant,scope: String): PhoneTaskReceipt =
        remoteTask(grant,scope,null)

    private fun remoteTask(grant: PhoneGrant,scope: String,text: String?): PhoneTaskReceipt {
        val ticket=start()
        require(grant==this.grant() && PhoneProtocol.memoryGrant(scope) && scope in grant.scopes)
        if(text!=null) require(PhoneProtocol.memoryScope(text)==scope)
        val status=text==null
        val kind=if(status) "task-status" else "task-submit"
        val request=JSONObject().put("device_id",grant.deviceId).put("scope",scope)
        if(text!=null) request.put("text",text)
        val challenge=post(if(status) PinnedLoopback.Route.TASK_STATUS_CHALLENGE else PinnedLoopback.Route.TASK_CHALLENGE,
            grant.certificate,request,ticket)
        require(challenge.keys().asSequence().toSet() == setOf("challenge_id","scope","message","expires_at") &&
            challenge.getString("scope")==scope)
        val id=challenge.getString("challenge_id")
        val expires=challenge.getLong("expires_at")
        val raw=PhoneProtocol.decode(challenge.getString("message"),4096)
        val claims=JSONObject(String(raw,Charsets.US_ASCII))
        PhoneProtocol.verifyTask(raw,kind,grant.deviceId,id,scope,expires,claims.getString("nonce"),grant.certificate,now())
        checkpoint(ticket)
        val body=JSONObject().put("device_id",grant.deviceId).put("challenge_id",id)
            .put("signature",identity.sign(raw,grant.fingerprint))
        if(text!=null) body.put("text",text)
        val result=post(if(status) PinnedLoopback.Route.TASK_STATUS_EXECUTE else PinnedLoopback.Route.TASK_EXECUTE,
            grant.certificate,body,ticket)
        checkpoint(ticket)
        require(result.getString("scope")==scope)
        val submitted=result.get("submitted") as? Boolean ?: error("Invalid task receipt")
        if(!submitted) {
            require(status && result.keys().asSequence().toSet()==setOf("scope","submitted"))
            return PhoneTaskReceipt(scope,false,null,null,false)
        }
        require(result.keys().asSequence().toSet()==setOf("scope","submitted","task_id","kind","status","created_at","content_sha256","verified_encrypted_readback"))
        val taskId=result.getString("task_id")
        val taskStatus=result.getString("status")
        val verified=result.get("verified_encrypted_readback") as? Boolean ?: error("Invalid verification flag")
        require(PhoneProtocol.id(taskId) && result.getString("kind")=="remember" &&
            result.getString("content_sha256")==scope.removePrefix("memory.submit:") &&
            taskStatus in setOf("completed","failed","resource_unavailable") && (!verified || taskStatus=="completed"))
        return PhoneTaskReceipt(scope,true,taskId,taskStatus,verified)
    }

    /** Delete the non-exportable identity locally; revoke the desktop grant separately. */
    fun forget() {
        cancel()
        synchronized(lock) {
            require(prefs.edit().clear().commit())
            identity.remove()
        }
    }
}
