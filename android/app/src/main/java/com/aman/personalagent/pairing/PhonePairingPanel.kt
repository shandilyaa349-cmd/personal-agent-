package com.aman.personalagent.pairing

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.CancellationException

/** Explicit owner enrollment and read-only snapshots. Never polls or uploads phone data. */
@Composable internal fun PhonePairingPanel(client: PhonePairingClient, stopped: Boolean, chooseQr: () -> Unit,
    importedOffer: String?, importStatus: String?, consumeImport: () -> Unit) {
    val scope = rememberCoroutineScope()
    var publicKey by remember { mutableStateOf<String?>(null) }
    var grant by remember { mutableStateOf<PhoneGrant?>(null) }
    var rawOffer by remember { mutableStateOf("") }
    var reviewed by remember { mutableStateOf<PhoneOffer?>(null) }
    var comparedPin by remember { mutableStateOf("") }
    var snapshot by remember { mutableStateOf<String?>(null) }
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
            reviewed=null;rawOffer="";comparedPin="";snapshot=null;selection=emptySet();synced=emptyMap()
            status="Stopped. No new reads; resume explicitly."
        }
    }
    fun action(block: suspend () -> Unit) {
        if (busy) return
        busy=true
        running=scope.launch {
            try { block() }
            catch (e: CancellationException) { snapshot=null;synced=emptyMap();status="Request cancelled; transient snapshots cleared.";throw e }
            catch (e: PhoneDenied) {
                snapshot=null;synced=emptyMap()
                status=when(e.code) {
                    401,403 -> "Desktop denied the device proof or exact scope. Check the grant or re-enroll."
                    409,423 -> "Desktop or grant is stopped, unavailable, or already used."
                    404 -> "Desktop does not support this request. Try an individually approved read only after reviewing the scope."
                    413 -> "Selected sync exceeds the bounded response size. No partial result retained; select fewer scopes."
                    else -> "Desktop read/enrollment failed (HTTP ${e.code})."
                }
            }
            catch (_: Exception) {
                snapshot=null;synced=emptyMap()
                status="Request not verified. Check the local USB bridge, expiry, TLS fingerprint and exact grant."
            } finally { busy=false }
        }
    }

    Card(modifier=Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth(),verticalArrangement=Arrangement.spacedBy(10.dp)) {
            Text("Private desktop link",style=MaterialTheme.typography.titleLarge)
            Text("Candidate: USB-only link to the paired desktop at ${PhoneProtocol.ENDPOINT}. Owner must authorize USB debugging and configure the local reverse bridge. No public API, LAN, cloud, owner access token, phone uploads or background sync.")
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
                            status="Desktop enrollment verified. Read only an exact approved scope below."
                        }
                    }) { Text("Authorize this exact paired device") }
                }
            }

            grant?.let { existing ->
                Text("Paired grant (desktop may revoke): ${existing.deviceId}")
                Text("Read-only. Each button requests a fresh signed challenge; results are not saved or acted on.")
                existing.scopes.forEach { allowed ->
                    OutlinedButton(enabled=!stopped&&!busy,onClick={
                        snapshot=null;synced=emptyMap()
                        action {
                            snapshot=withContext(Dispatchers.IO){client.snapshot(existing,allowed)}
                            status="Verified scoped snapshot. Read-only; no action executed."
                        }
                    }) { Text("Read $allowed") }
                }
                snapshot?.let { value -> SelectionContainer { Text(value) } }
                Text("One-time sync: select specific previously granted scopes. Only a manual button press requests them; no automatic polling or background sync. A follow-up sync may return unchanged results without message data.")
                existing.scopes.forEach { allowed ->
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
                    result.snapshot?.let { value -> SelectionContainer { Text(value) } }
                }
                TextButton(enabled=!busy,onClick={snapshot=null;synced=emptyMap();selection=emptySet();client.cancel();status="Transient snapshots and cursors cleared."}) { Text("Clear snapshots and cursors") }
                Text("For a rotated/expired TLS pin or a revoked grant, revoke this device first on the trusted desktop, then remove this phone identity and enroll again.")
            }
            if (publicKey != null) {
                OutlinedButton(enabled=!busy,onClick={confirmForget=true}) { Text("Remove local pairing identity") }
            }
            if (busy) TextButton(onClick={running?.cancel();client.cancel();reviewed=null;comparedPin="";snapshot=null;synced=emptyMap();selection=emptySet();status="Cancellation requested."}) { Text("Cancel request") }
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
                status="Local signing key and grant removed. Desktop revocation must be confirmed separately."
            }
        }) { Text("Remove identity") }},
        dismissButton={TextButton(onClick={confirmForget=false}) { Text("Cancel") }}
    )
}
