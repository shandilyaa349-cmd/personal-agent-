package com.aman.personalagent.pairing

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.CancellationException
import org.json.JSONObject

/** Explicit owner enrollment, scoped foreground reads and approved laptop background drafts. */
@Composable internal fun PhonePairingPanel(client: PhonePairingClient, stopped: Boolean, chooseQr: () -> Unit,
    importedOffer: String?, importStatus: String?, consumeImport: () -> Unit) {
    val scope = rememberCoroutineScope()
    val focusManager = LocalFocusManager.current
    var publicKey by remember { mutableStateOf<String?>(null) }
    var grant by remember { mutableStateOf<PhoneGrant?>(null) }
    var rawOffer by remember { mutableStateOf("") }
    var reviewed by remember { mutableStateOf<PhoneOffer?>(null) }
    var comparedPin by remember { mutableStateOf("") }
    var snapshot by remember { mutableStateOf<String?>(null) }
    var chatText by remember { mutableStateOf("") }
    var chatReceipt by remember { mutableStateOf<String?>(null) }
    var chatRequestId by remember { mutableStateOf<String?>(null) }
    var remoteText by remember { mutableStateOf("") }
    var remoteConfirmed by remember { mutableStateOf(false) }
    var remoteReceipt by remember { mutableStateOf<PhoneTaskReceipt?>(null) }
    var selection by remember { mutableStateOf<Set<String>>(emptySet()) }
    var synced by remember { mutableStateOf<Map<String,PhoneSyncItem>>(emptyMap()) }
    var status by remember { mutableStateOf("No desktop request made.") }
    var busy by remember { mutableStateOf(false) }
    var running by remember { mutableStateOf<Job?>(null) }
    var confirmForget by remember { mutableStateOf(false) }

    fun refreshLocal() {
        scope.launch {
            val (key,saved) = withContext(Dispatchers.IO) { runCatching { client.publicKey() to client.grant() }.getOrDefault(null to null) }
            publicKey = key
            grant = saved
        }
    }
    LaunchedEffect(Unit) { refreshLocal() }
    LaunchedEffect(importedOffer,importStatus) {
        if (!stopped) {
            importedOffer?.let { rawOffer=it;reviewed=null;comparedPin="" }
            importStatus?.let { status=it }
        }
        if(importedOffer!=null || importStatus!=null) consumeImport()
    }
    DisposableEffect(client) { onDispose { client.cancel() } }
    LaunchedEffect(stopped) {
        if (stopped) {
            running?.cancel();client.cancel()
            reviewed=null;rawOffer="";comparedPin="";snapshot=null;selection=emptySet();synced=emptyMap();remoteText="";remoteConfirmed=false;remoteReceipt=null
            chatText="";chatReceipt=null;chatRequestId=null
            status="Stopped. No new reads or remote task submissions; resume explicitly."
        }
    }
    fun action(remote: Boolean = false, block: suspend () -> Unit) {
        if (busy) return
        busy=true
        running=scope.launch {
            try { block() }
            catch (e: CancellationException) { snapshot=null;synced=emptyMap();remoteText="";remoteConfirmed=false;remoteReceipt=null;status=if(remote) "Request cancelled; desktop outcome not confirmed. Check own task status." else "Request cancelled; transient snapshots cleared.";throw e }
            catch (e: PhoneDenied) {
                snapshot=null;synced=emptyMap();remoteReceipt=null
                status=when(e.code) {
                    401,403 -> "Desktop denied the device proof or exact scope. Check the grant or re-enroll."
                    409,423 -> if(remote) "Desktop/grant stopped or spent. Check own status; do not retry submit." else "Desktop or grant is stopped, unavailable, or already used."
                    404 -> if(remote) "Desktop does not support this scoped task request." else "Desktop does not support this request. Try an individually approved read only after reviewing the scope."
                    413 -> "Selected sync exceeds the bounded response size. No partial result retained; select fewer scopes."
                    else -> "Desktop read/enrollment failed (HTTP ${e.code})."
                }
            }
            catch (_: Exception) {
                snapshot=null;synced=emptyMap();remoteReceipt=null
                status=if(remote) "Remote outcome not confirmed. Query own task status; no automatic retry." else "Request not verified. Check the local USB bridge, expiry, TLS fingerprint and exact grant."
            } finally { busy=false }
        }
    }

    Card(modifier=Modifier.fillMaxWidth().testTag("companion-phone-pairing")) {
        Column(Modifier.fillMaxWidth(),verticalArrangement=Arrangement.spacedBy(10.dp)) {
            Text("Private desktop link",style=MaterialTheme.typography.titleLarge)
            Text("Candidate: USB-only link to the paired desktop at ${PhoneProtocol.ENDPOINT}. Owner must authorize USB debugging and configure the local reverse bridge. No public API, LAN, cloud or owner access token. Background chat runs only on the paired laptop; refresh is explicit.")
            Text(status)
            if (publicKey == null) {
                Button(enabled=!busy&&!stopped,onClick={
                    action {
                        publicKey=withContext(Dispatchers.IO){client.createIdentity()}
                        status="Non-exportable Android Keystore P-256 identity created. Compare the fingerprint on the desktop."
                    }
                }) { Text("Create phone identity") }
            } else {
                Text("Phone public key (copy only this public value for the desktop offer)")
                SelectionContainer { Text(publicKey.orEmpty()) }
                Text("Phone fingerprint (compare full value)")
                SelectionContainer { Text(publicKey?.let { runCatching { client.fingerprint(it) }.getOrDefault("Unavailable") }.orEmpty()) }
            }

            if (grant == null && publicKey != null) {
                Text("Paste the desktop's exact offer JSON or choose its QR image. No camera or automatic import. Nothing is sent during review. Compare the phone fingerprint and full desktop TLS certificate SHA-256 over your trusted USB/desktop interface.")
                OutlinedButton(enabled=!stopped&&!busy,onClick=chooseQr) { Text("Choose QR image") }
                OutlinedTextField(value=rawOffer,onValueChange={
                    rawOffer=it.take(12000);reviewed=null;comparedPin="";snapshot=null
                },modifier=Modifier.fillMaxWidth(),enabled=!stopped&&!busy,label={Text("Desktop offer JSON")},maxLines=6)
                Button(enabled=!busy&&!stopped&&rawOffer.isNotBlank(),onClick={
                    action {
                        reviewed=withContext(Dispatchers.IO){client.prepareOffer(rawOffer)}
                        comparedPin=""
                        status="Offer bytes and exact scopes checked locally. No connection attempted."
                    }
                }) { Text("Review pasted offer") }
                reviewed?.let { offer ->
                    Text("Approved device key: ${offer.fingerprint}")
                    Text("Exact allowed operations: ${offer.scopes.joinToString()}")
                    SelectionContainer { Text("Desktop TLS certificate SHA-256:\n${offer.certificate}") }
                    Text("Copy the full certificate SHA-256 independently from your trusted desktop display, not from an untrusted QR message.")
                    OutlinedTextField(value=comparedPin,onValueChange={comparedPin=it.take(64)},singleLine=true,
                        label={Text("Confirmed desktop certificate SHA-256")},enabled=!stopped&&!busy,modifier=Modifier.fillMaxWidth())
                    Button(enabled=!stopped&&!busy&&comparedPin==offer.certificate,onClick={
                        action {
                            val requested=comparedPin
                            grant=withContext(Dispatchers.IO){client.enroll(offer,requested)}
                            rawOffer="";reviewed=null;comparedPin=""
                            status="Desktop enrollment verified. Use only the exact owner-approved scopes below."
                        }
                    }) { Text("Authorize this exact paired device") }
                }
            }

            grant?.let { existing ->
                Text("Paired grant (desktop may revoke): ${existing.deviceId}")
                Text("Read sections request signed challenges; results are transient on this phone.")
                existing.scopes.filter(PhoneProtocol::scope).forEach { allowed ->
                    OutlinedButton(enabled=!stopped&&!busy,onClick={
                        snapshot=null;synced=emptyMap()
                        action {
                            snapshot=withContext(Dispatchers.IO){client.snapshot(existing,allowed)}
                            status="Verified scoped snapshot. Read-only; no action executed."
                        }
                    }) { Text("Read $allowed") }
                }
                snapshot?.let { value -> SelectionContainer { Text(value) } }
                Text("Objective reads show only host-reviewed progress and counts. Artifact reads show registration metadata, not file download or integrity proof.")
                Text("One-time sync: select specific previously granted scopes. Only a manual button press requests them; no automatic polling or background sync. A follow-up sync may return unchanged results without message data.")
                existing.scopes.filter(PhoneProtocol::scope).forEach { allowed ->
                    androidx.compose.foundation.layout.Row(verticalAlignment=androidx.compose.ui.Alignment.CenterVertically) {
                        Checkbox(checked=allowed in selection,enabled=!stopped&&!busy,onCheckedChange={ check ->
                            selection=if(check) selection+allowed else selection-allowed
                            synced=synced.filterKeys { it in selection }
                        })
                        Text(allowed)
                    }
                }
                Button(enabled=!stopped&&!busy&&selection.isNotEmpty(),onClick={
                    val operations=selection.toList().sorted()
                    val retained=synced.filterKeys { it in selection }
                    snapshot=null
                    action {
                        val result=withContext(Dispatchers.IO){client.sync(existing,operations,retained)}
                        synced=result
                        status="Verified one-time sync: "+result.size+" scoped snapshots; "+result.values.count { it.changed }+" changed. No action executed."
                    }
                }) { Text("Sync selected scopes once") }
                synced.values.forEach { result ->
                    Text(result.operation+" • "+(if(result.changed) "changed" else "unchanged (in-memory prior result)"))
                    result.snapshot?.let { value ->
                        if(!result.operation.startsWith("session.read:") && !result.operation.startsWith("chat_progress.read:")) SelectionContainer { Text(value) }
                        else if(existing.scopes.none { PhoneProtocol.chatGrant(it) && it.substringAfter(':')==result.operation.substringAfter(':') }) SelectionContainer { Text(value) }
                    }
                }
                TextButton(enabled=!busy,onClick={snapshot=null;synced=emptyMap();selection=emptySet();client.cancel();status="Transient snapshots and cursors cleared."}) { Text("Clear snapshots and cursors") }
                existing.scopes.singleOrNull(PhoneProtocol::memoryGrant)?.let { approvedScope ->
                    Text("One exact encrypted memory task",style=MaterialTheme.typography.titleMedium)
                    Text("Laptop owner authorized only one literal memory text by its SHA-256. Enter that same non-sensitive text, confirm it, then submit once. No arbitrary commands, files, programs, external tools or messages.")
                    SelectionContainer { Text(approvedScope) }
                    OutlinedTextField(value=remoteText,onValueChange={
                        remoteText=it.take(500);remoteConfirmed=false
                    },singleLine=true,enabled=!stopped&&!busy,label={Text("Exact owner-approved memory text")},modifier=Modifier.fillMaxWidth())
                    val matches=runCatching { PhoneProtocol.memoryScope(remoteText)==approvedScope }.getOrDefault(false)
                    androidx.compose.foundation.layout.Row(verticalAlignment=androidx.compose.ui.Alignment.CenterVertically) {
                        Checkbox(checked=remoteConfirmed,enabled=!stopped&&!busy&&matches,
                            onCheckedChange={remoteConfirmed=it})
                        Text("I reviewed this exact text and authorize writing it to the laptop encrypted memory once.")
                    }
                    Button(enabled=!stopped&&!busy&&matches&&remoteConfirmed&&remoteReceipt?.submitted!=true,onClick={
                        val text=remoteText
                        remoteText="";remoteConfirmed=false;remoteReceipt=null
                        action(remote=true) {
                            val result=withContext(Dispatchers.IO){client.submitMemory(existing,text)}
                            remoteReceipt=result
                            status=if(result.verified) "Laptop encrypted memory write and readback verified." else "Laptop reports ${result.status}; no verified completion."
                        }
                    }) { Text("Submit approved memory once") }
                    OutlinedButton(enabled=!stopped&&!busy,onClick={
                        action(remote=true) {
                            val result=withContext(Dispatchers.IO){client.memoryStatus(existing,approvedScope)}
                            remoteReceipt=result
                            status=if(!result.submitted) "Laptop reports no task submitted for this grant."
                                else if(result.verified) "Own laptop encrypted-memory task verified."
                                else "Laptop task returned ${result.status}; no verified completion."
                        }
                    }) { Text("Check own laptop task status") }
                    remoteReceipt?.let { receipt ->
                        if(receipt.submitted) {
                            Text("Task: ${receipt.taskId} • ${receipt.status}")
                            Text(if(receipt.verified) "Exact encrypted readback verified on the laptop." else "No verified encrypted completion.")
                        } else Text("No task submitted for this exact grant.")
                    }
                    Text("If submission is interrupted, query the status. Do not retry blindly. Desktop STOP or revocation refuses future proofs.")
                }
                existing.scopes.filter(PhoneProtocol::chatGrant).forEach { allowed ->
                    val sid=allowed.substringAfter(':')
                    Text("Background assistant chat",style=MaterialTheme.typography.titleMedium)
                    Text("Send one message to the authorized laptop session. Laptop local AI works independently while this screen is closed; no external actions or tools. Laptop/USB must be available to refresh.")
                    OutlinedTextField(value=chatText,onValueChange={chatText=it.take(500);chatRequestId=null},enabled=!stopped&&!busy,singleLine=true,
                        label={Text("Message to assistant")},modifier=Modifier.fillMaxWidth().testTag("companion-chat-input"))
                    Button(modifier=Modifier.testTag("companion-chat-send"),enabled=!stopped&&!busy&&chatText.isNotBlank(),onClick={
                        focusManager.clearFocus()
                        val text=chatText.trim();val rid=chatRequestId ?: java.util.UUID.randomUUID().toString().replace("-","")
                        chatRequestId=rid
                        chatReceipt=null
                        action(remote=true) {
                            val result=withContext(Dispatchers.IO){client.submitChat(existing,allowed,text,rid)}
                            chatReceipt=result;chatText="";chatRequestId=null
                            status="Laptop accepted background turn: $result. You may close this screen; refresh when you return."
                        }
                    }) { Text(if(chatRequestId!=null) "Retry same message safely" else "Send background message") }
                    chatReceipt?.let { Text("Last acceptance: $it",modifier=Modifier.testTag("companion-chat-acceptance")) }
                    OutlinedButton(modifier=Modifier.testTag("companion-chat-refresh"),enabled=!stopped&&!busy,onClick={
                        action {
                            val snapshots=withContext(Dispatchers.IO){client.sync(existing,listOf("chat_progress.read:"+sid,"session.read:"+sid).sorted(),emptyMap())}
                            synced=snapshots;snapshot=null;status="Verified laptop progress and conversation refreshed."
                        }
                    }) { Text("Refresh chat and progress") }
                    // Only render the snapshots that were validated by the bound, signed sync.
                    synced["chat_progress.read:"+sid]?.snapshot?.let { raw ->
                        val data=JSONObject(raw)
                        if(data.optString("status")=="resource_unavailable") Text("Laptop progress unavailable")
                        else {
                            val jobs=data.getJSONArray("jobs")
                            if(jobs.length()==0) Text("No laptop background turns yet.")
                            for(index in 0 until jobs.length()) {
                                val job=jobs.getJSONObject(index)
                                Text("Laptop turn "+(index+1)+": "+job.getString("state").replace('_',' '),
                                    style=MaterialTheme.typography.labelMedium)
                            }
                        }
                    }
                    synced["session.read:"+sid]?.snapshot?.let { raw ->
                        val data=JSONObject(raw)
                        if(data.optString("status")=="resource_unavailable") Text("Laptop conversation unavailable")
                        else {
                            val messages=data.getJSONArray("messages")
                            if(messages.length()==0) Text("No laptop messages yet.")
                            for(index in 0 until messages.length()) {
                                val message=messages.getJSONObject(index)
                                val user=message.getString("role")=="user"
                                Surface(modifier=Modifier.fillMaxWidth(),shape=MaterialTheme.shapes.medium,
                                    color=if(user) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant) {
                                    Column(Modifier.fillMaxWidth().padding(12.dp)) {
                                        Text(if(user) "You" else "Assistant",style=MaterialTheme.typography.labelMedium)
                                        SelectionContainer { Text(message.getString("text")) }
                                        Text(message.getString("status").replace('_',' '),style=MaterialTheme.typography.labelSmall)
                                    }
                                }
                            }
                        }
                    }
                    Text("If sending was interrupted, refresh first. Retrying unchanged text on this screen reuses its original request ID; no automatic resubmission.")
                }
                Text("For a rotated/expired TLS pin or a revoked grant, revoke this device first on the trusted desktop, then remove this phone identity and enroll again.")
            }
            if (publicKey != null) {
                OutlinedButton(enabled=!busy,onClick={confirmForget=true}) { Text("Remove local pairing identity") }
            }
            if (busy) TextButton(onClick={running?.cancel();client.cancel();reviewed=null;comparedPin="";snapshot=null;synced=emptyMap();selection=emptySet();remoteText="";remoteConfirmed=false;remoteReceipt=null;status="Cancellation requested. If you submitted a task, check its own status."}) { Text("Cancel request") }
        }
    }
    if (confirmForget) AlertDialog(
        onDismissRequest={confirmForget=false},title={Text("Remove local device identity?")},
        text={Text("This deletes the local grant and non-exportable signing key. Revoke the matching device on the desktop too. A fresh enrollment will require a new identity.")},
        confirmButton={TextButton(onClick={
            confirmForget=false
            action {
                withContext(Dispatchers.IO){client.forget()}
                publicKey=null;grant=null;reviewed=null;rawOffer="";comparedPin="";snapshot=null;synced=emptyMap();selection=emptySet()
                remoteText="";remoteConfirmed=false;remoteReceipt=null;chatText="";chatReceipt=null;chatRequestId=null
                status="Local signing key and grant removed. Desktop revocation must be confirmed separately."
            }
        }) { Text("Remove identity") }},
        dismissButton={TextButton(onClick={confirmForget=false}) { Text("Cancel") }}
    )
}
