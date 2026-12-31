package com.aman.personalagent

import android.Manifest
import android.app.role.RoleManager
import android.os.Build
import android.os.Bundle
import android.content.Intent
import android.net.Uri
import android.content.pm.PackageManager
import android.provider.Settings
import android.provider.AlarmClock
import android.provider.CalendarContract
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.aman.personalagent.ai.*
import com.aman.personalagent.agent.*
import com.aman.personalagent.calls.CallBridge
import com.aman.personalagent.memory.*
import com.aman.personalagent.notifications.*
import com.aman.personalagent.pairing.PhonePairingClient
import com.aman.personalagent.pairing.PhonePairingPanel
import com.aman.personalagent.pairing.PhoneQrImport
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date

private val Ink = Color(0xFF0B171C)
private val Panel = Color(0xFF15282E)
private val Mint = Color(0xFF45E3AA)
private val Muted = Color(0xFFADC4C8)
private val Alert = Color(0xFFFFBB85)

class MainActivity : ComponentActivity() {
    private var refresh by mutableIntStateOf(0)
    private var pendingDocument: String? = null
    private var documentStatus by mutableStateOf<String?>(null)
    private val saveDocument = registerForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        val body = pendingDocument
        pendingDocument = null
        documentStatus = if(uri == null) "Document export cancelled."
        else if(body == null || getSharedPreferences("agent_control", MODE_PRIVATE).getBoolean("stopped",false)) "Export cancelled; no content written."
        else runCatching {
            require(uri.scheme == "content")
            requireNotNull(contentResolver.openOutputStream(uri,"wt")).use { it.write(body.toByteArray(Charsets.UTF_8)) }
            "Text document written to the selected location."
        }.getOrDefault("Document export failed; no success confirmed.")
    }

    private var voice: OfflineVoice? = null
    private var voiceMuted by mutableStateOf(true)
    private var voicePhase by mutableStateOf(VoicePhase.IDLE)
    private var voiceReview by mutableStateOf<String?>(null)
    private val conversationGate=VoiceConversationGate()
    private val conversationHandler=android.os.Handler(android.os.Looper.getMainLooper())
    private var conversationActive by mutableStateOf(false)
    private var conversationCount by mutableIntStateOf(0)
    private var conversationText by mutableStateOf<String?>(null)
    private var conversationLastReply: String?=null
    private fun cancelConversation() {
        conversationGate.cancel()
        conversationHandler.removeCallbacksAndMessages(null)
        conversationActive=false
        conversationText=null
        conversationLastReply=null
    }
    private fun conversationAllowed(ticket: Long): Boolean =
        conversationActive && conversationGate.current(ticket,android.os.SystemClock.elapsedRealtime()) &&
        voiceAllowed() && checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED

    private fun startConversation(language: ReplyLanguage,onStop: () -> Unit,notify: (String) -> Unit) {
        if(!voiceAllowed() || voicePhase!=VoicePhase.IDLE || conversationActive ||
            checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) {
            notify("Foreground voice and microphone permission are required; tap Start again after review.")
            return
        }
        discardVoiceReview()
        val ticket=conversationGate.begin(android.os.SystemClock.elapsedRealtime(),true) ?: return
        conversationActive=true
        conversationCount=0
        conversationText=null
        conversationLastReply=null
        conversationHandler.postDelayed({
            if(conversationGate.owns(ticket)) { releaseVoice();notify("Conversation ended at its ninety-second limit.") }
        },VoiceConversationGate.MAX_MILLIS)
        notify("Limited conversation active. Use End, Cancel, Mute or Stop at any time.")
        conversationListen(ticket,language,onStop,notify)
    }

    private fun conversationListen(ticket: Long,language: ReplyLanguage,onStop: () -> Unit,notify: (String) -> Unit) {
        if(!conversationAllowed(ticket)) { if(conversationGate.owns(ticket)) releaseVoice();return }
        val instance=voiceInstance()
        val accepted=instance.listen(onText={ text ->
            if(!conversationAllowed(ticket) || voice!==instance ||
                !conversationGate.acceptInput(ticket,android.os.SystemClock.elapsedRealtime())) return@listen
            conversationCount=conversationGate.turns
            if(CommandRouter.parse(text)==LocalCommand.Stop || parseVoiceCommand(text)==VoiceCommand.STOP) {
                onStop()
                return@listen
            }
            val response=LocalVoiceConversation.reply(text,language,Date(),conversationLastReply)
            if(response==null) {
                // Unknown input or any task is a manual-review handoff, not an execution.
                releaseVoice()
                if(DraftAssistant.isSensitive(text)) { notify("Sensitive input rejected.");return@listen }
                command=text.take(500)
                voiceOrigin=command
                voiceReview=VoiceReview.reply(language,CommandRouter.parse(text)!=LocalCommand.Unsupported || DeviceActionRouter.parse(text)!=null)
                notify("Conversation ended. Review this draft on screen before running; no action executed.")
                return@listen
            }
            conversationText=response
            conversationLastReply=response
            instance.speak(response,language){spoken->
                if(!conversationAllowed(ticket) || voice!==instance) return@speak
                if(!conversationGate.speechDone(ticket,android.os.SystemClock.elapsedRealtime(),spoken)) {
                    releaseVoice()
                    notify(if(spoken) "Limited conversation finished." else "Offline speech unavailable. Conversation ended.")
                } else {
                    conversationHandler.postDelayed({
                        if(conversationAllowed(ticket) && conversationGate.next(ticket,android.os.SystemClock.elapsedRealtime())) {
                            conversationListen(ticket,language,onStop,notify)
                        } else if(conversationGate.owns(ticket)) { releaseVoice();notify("Conversation ended before the next turn.") }
                    },500L)
                }
            }
        },onError={ error ->
            if(conversationAllowed(ticket) && voice===instance) { releaseVoice();notify(error+" Conversation ended.") }
        },language=language)
        if(!accepted && conversationActive) { releaseVoice();notify("On-device recognition unavailable. Conversation ended.") }
    }

    private var command by mutableStateOf("")
    private var voiceOrigin: String?=null
    private fun discardVoiceReview() {
        if(voiceOrigin!=null && voiceOrigin==command) command=""
        voiceOrigin=null
        voiceReview=null
    }
    private var transcriptDraft by mutableStateOf<TranscriptDraft?>(null)
    private var transcriptStatus by mutableStateOf("No transcript selected.")
    private var transcriptSaving by mutableStateOf(false)
    private var transcriptImporting by mutableStateOf(false)
    private var transcriptRequested=false
    @Volatile private var transcriptGeneration=0L
    private val transcriptPicker=registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (transcriptRequested) {
            transcriptRequested=false
            val generation=transcriptGeneration
            if(uri==null) transcriptStatus="Transcript selection cancelled."
            else {
                transcriptImporting=true
                transcriptStatus="Reading the selected text locally..."
                lifecycleScope.launch {
                val parsed=withContext(Dispatchers.IO){runCatching { TranscriptImport.read(contentResolver,uri) {
                    generation==transcriptGeneration && !agentStopped()
                } }.getOrNull()}
                if(generation==transcriptGeneration && !agentStopped()) {
                    transcriptImporting=false
                    transcriptDraft=parsed
                    transcriptStatus=if(parsed!=null) "Text imported locally. Review and confirm consent before saving."
                        else "Import rejected: use non-sensitive UTF-8 plain text within the stated limits."
                }
            }
            }
        }
    }

    private fun agentStopped() = getSharedPreferences("agent_control",MODE_PRIVATE).getBoolean("stopped",false)
    private fun discardTranscript() {
        transcriptGeneration++;transcriptRequested=false;transcriptImporting=false;transcriptDraft=null
        transcriptStatus="Draft discarded. Nothing saved."
    }
    private fun chooseTranscript(consent: Boolean) {
        if(!consent || !foreground || !phoneFocus || agentStopped() || transcriptSaving || transcriptImporting) return
        transcriptGeneration++;transcriptRequested=true;transcriptDraft=null
        transcriptStatus="Choose an existing plain-text transcript you have permission to use."
        runCatching { transcriptPicker.launch("text/plain") }.onFailure {
            transcriptRequested=false;transcriptStatus="Text picker unavailable."
        }
    }
    private fun saveTranscript(consent: Boolean) {
        if(!consent || !foreground || !phoneFocus || agentStopped() || transcriptSaving) return
        val approved=transcriptDraft ?: return
        val generation=++transcriptGeneration
        transcriptDraft=null;transcriptSaving=true
        lifecycleScope.launch {
            val saved=runCatching {
                withContext(Dispatchers.IO) {
                    check(generation==transcriptGeneration && foreground && !agentStopped())
                    val id=java.util.UUID.randomUUID().toString()
                    val encrypted=MemoryCrypto.encrypt(approved.storedText(),id)
                    check(generation==transcriptGeneration && foreground && !agentStopped())
                    LocalMemory.dao(this@MainActivity).addEntry(AgentEntry(id,"note",System.currentTimeMillis(),encrypted.bytes,encrypted.nonce))
                }
            }.isSuccess
            transcriptSaving=false
            transcriptStatus=if(saved) "Approved note saved encrypted in local History." else "Note was not confirmed saved; review before retrying."
        }
    }

    @Volatile private var foreground = false
    @Volatile private var phoneFocus = false
    private var pairingEpoch by mutableIntStateOf(0)
    private var reviewEpoch by mutableIntStateOf(0)
    private var permissionStatus by mutableStateOf<String?>(null)
    private var qrData by mutableStateOf<String?>(null)
    private var qrStatus by mutableStateOf<String?>(null)
    private var qrRequested = false
    private var qrGeneration = 0L
    private val qrPicker = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (qrRequested) {
            qrRequested = false
            val generation = qrGeneration
            if (uri != null) lifecycleScope.launch {
                val decoded=withContext(Dispatchers.IO){runCatching { PhoneQrImport.read(contentResolver,uri) }.getOrNull()}
                if(generation==qrGeneration && !getSharedPreferences("agent_control",MODE_PRIVATE).getBoolean("stopped",false)) {
                    qrData=decoded
                    qrStatus=if(decoded==null) "QR image could not be decoded within size limits." else "QR text imported. Review before any connection."
                }
            }
        }
    }
    private fun choosePairingQr() {
        if (!foreground || !phoneFocus || getSharedPreferences("agent_control",MODE_PRIVATE).getBoolean("stopped",false)) return
        qrRequested=true;qrData=null;qrStatus=null;qrGeneration++
        qrPicker.launch("image/*")
    }
    private val phonePairing by lazy { PhonePairingClient(this, stopped = {
        getSharedPreferences("agent_control", MODE_PRIVATE).getBoolean("stopped",false) || !foreground || !phoneFocus
    }) }
    private fun releasePhonePairing() { phonePairing.cancel(); pairingEpoch++ }
    private fun voiceAllowed(): Boolean = VoiceSafety.mayUseAudio(foreground,phoneFocus,agentStopped(),voiceMuted) &&
        runCatching { getSystemService(android.media.AudioManager::class.java)?.mode == android.media.AudioManager.MODE_NORMAL }.getOrDefault(false)
    private fun releaseVoice() {
        val previous=voice
        voice=null
        cancelConversation()
        discardVoiceReview()
        previous?.close()
        voicePhase=VoicePhase.IDLE
    }
    private fun muteVoice() {
        voiceMuted=true
        releaseVoice()
    }
    private fun toggleVoice(): String {
        if(!voiceMuted) {
            muteVoice()
            return "Voice muted; microphone and speech output released."
        }
        if(!VoiceSafety.mayInteract(foreground,phoneFocus,agentStopped()) ||
            !runCatching { getSystemService(android.media.AudioManager::class.java)?.mode == android.media.AudioManager.MODE_NORMAL }.getOrDefault(false)) return "Voice remains muted; foreground audio must be available outside calls."
        voiceMuted=false
        return "Voice controls enabled. Tap an explicit one-shot voice command, note or TTS test."
    }
    private fun voiceStateLabel(): String = if (voiceMuted) "VOICE MUTED" else when(voicePhase) {
        VoicePhase.IDLE, VoicePhase.CLOSED -> "VOICE READY (not listening)"
        VoicePhase.LISTEN_REQUESTED -> "ON-DEVICE LISTEN REQUEST ACTIVE"
        VoicePhase.LISTEN_READY -> "ON-DEVICE PROVIDER READY"
        VoicePhase.SPEECH_DETECTED -> "SPEECH DETECTED BY PROVIDER"
        VoicePhase.RESULT_PENDING -> "WAITING FOR FINAL RECOGNITION"
        VoicePhase.SPEECH_PREPARING -> "PREPARING OFFLINE SPEECH"
        VoicePhase.SPEAKING -> "OFFLINE SPEECH ACTIVE"
    }
    private fun voiceInstance(): OfflineVoice {
        voice?.let { return it }
        lateinit var instance: OfflineVoice
        instance=OfflineVoice(this,foregroundConsent={voiceAllowed() && (!conversationActive ||
            checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)},onPhase={ phase ->
            if(voice===instance) {
                if(phase==VoicePhase.CLOSED) { voice=null;cancelConversation();discardVoiceReview();voiceMuted=true;voicePhase=VoicePhase.IDLE }
                else voicePhase=phase
            }
        })
        voice=instance
        return instance
    }
    private val notificationPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (!granted) CommunicationTasks.setEnabled(this,false)
        permissionStatus=PermissionGate.notificationNotice(granted)
        refresh++
    }
    private val microphonePermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        // Permission results never start speech. The owner must explicitly tap again.
        if (!granted) muteVoice()
        permissionStatus=PermissionGate.microphoneNotice(granted)
        refresh++
    }
    private val roleRequest = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val granted=CallBridge.hasRole(this)
        if (!granted && !CallBridge.routeAvailable(this)) CallBridge.setEnabled(this,false)
        permissionStatus=PermissionGate.screeningNotice(granted)
        refresh++
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(
                primary = Mint, onPrimary = Ink, background = Ink, surface = Panel, onSurface = Color(0xFFE8F3F2),
                onBackground = Color(0xFFE8F3F2), secondary = Alert, error = Color(0xFFFFA3A3)
            )) { Dashboard() }
        }
    }
    override fun onResume() {
        super.onResume()
        foreground=true;phoneFocus=hasWindowFocus()
        NotificationBridge.reconcileSystemPermission(this)
        if(!CallBridge.routeAvailable(this)) CallBridge.setEnabled(this,false)
        if(CommunicationTasks.enabled(this) && !CommunicationTasks.notificationsAllowed(this)) CommunicationTasks.setEnabled(this,false)
        refresh++
    }
    override fun onPause() {
        foreground = false
        reviewEpoch++
        muteVoice()
        if(!transcriptRequested && (transcriptDraft!=null || transcriptSaving || transcriptImporting)) discardTranscript()
        releasePhonePairing()
        super.onPause()
    }
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        phoneFocus=hasFocus
        if (!hasFocus) { muteVoice(); releasePhonePairing() }
    }
    override fun onDestroy() { muteVoice();discardTranscript();releasePhonePairing();super.onDestroy() }

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable private fun Dashboard() {
        val messages by NotificationBridge.messages.collectAsStateWithLifecycle()
        val connected by NotificationBridge.connected.collectAsStateWithLifecycle()
        val calls by CallBridge.events.collectAsStateWithLifecycle()
        val memory by LocalMemory.dao(this).recent().collectAsStateWithLifecycle(initialValue = emptyList())
        val reminders by LocalMemory.dao(this).reminders().collectAsStateWithLifecycle(initialValue = emptyList())
        var enabled by remember(refresh) { mutableStateOf(NotificationBridge.isEnabled(this)) }
        val listenerGranted=remember(refresh){NotificationBridge.systemGranted(this)}
        val notificationDeliveryGranted=remember(refresh){androidx.core.app.NotificationManagerCompat.from(this).areNotificationsEnabled()}
        var rememberMessages by remember(refresh) { mutableStateOf(LocalMemory.enabled(this)) }
        var callEnabled by remember(refresh) { mutableStateOf(CallBridge.isEnabled(this)) }
        var tasksEnabled by remember(refresh) { mutableStateOf(CommunicationTasks.enabled(this)) }
        var summaryScheduling by remember { mutableStateOf(false) }
        var tab by remember { mutableIntStateOf(4) }
        val entries by LocalMemory.dao(this).entries().collectAsStateWithLifecycle(initialValue=emptyList())
        var recordFilter by remember { mutableStateOf("All") }
        var deviceAction by remember { mutableStateOf<DeviceAction?>(null) }
        val agentPrefs = remember { getSharedPreferences("agent_control", MODE_PRIVATE) }
        var stopped by remember { mutableStateOf(agentPrefs.getBoolean("stopped",false)) }
        var pendingDelete by remember { mutableStateOf<String?>(null) }
        var language by remember { mutableStateOf(ReplyLanguage.HINGLISH) }
        var selected by remember { mutableStateOf<PendingMessage?>(null) }
        var draft by remember { mutableStateOf("") }
        var confirmSend by remember { mutableStateOf(false) }
        var confirmErase by remember { mutableStateOf(false) }
        var status by remember { mutableStateOf("No external actions performed.") }
        var transcriptConsent by remember { mutableStateOf(false) }
        var summary by remember { mutableStateOf<Pair<Int, Int>?>(null) }
        val scope = rememberCoroutineScope()
        val listState = rememberLazyListState()
        val focusManager = LocalFocusManager.current
        val stopAll: () -> Unit = {
            stopped = true; agentPrefs.edit().putBoolean("stopped",true).commit()
            muteVoice();discardTranscript();transcriptConsent=false
            releasePhonePairing()
            qrRequested=false;qrGeneration++;qrData=null;qrStatus=null
            NotificationBridge.setEnabled(this, false); enabled = false
            CallBridge.setEnabled(this, false); CallBridge.clear(); callEnabled = false
            LocalMemory.setEnabled(this, false); rememberMessages = false
            CommunicationTasks.setEnabled(this, false); tasksEnabled = false
            selected = null; draft = ""; confirmSend = false; deviceAction = null; pendingDocument = null
            status = "Stopped. Voice, monitoring, reply actions, call observation and scheduled work disabled. Stored memory can be erased separately."
        }
        val getSummary: () -> Unit = {
            scope.launch {
                summary = runCatching { withContext(Dispatchers.IO) { LocalMemory.summary(this@MainActivity) } }.getOrNull()
                tab = 1
            }
        }
        val openMessage: (PendingMessage) -> Unit = { entry ->
            selected = entry
            val initial = DraftAssistant.assess(entry.text, entry.title, language).draft.orEmpty()
            val requestedLanguage = language
            draft = initial
            scope.launch {
                val context = runCatching { withContext(Dispatchers.IO) { LocalMemory.recentContext(this@MainActivity, entry.conversationId) } }.getOrDefault(emptyList())
                if (selected?.id == entry.id && draft == initial && language == requestedLanguage) {
                    draft = DraftAssistant.assess(entry.text, entry.title, requestedLanguage, context).draft.orEmpty()
                }
            }
        }
        LaunchedEffect(messages, enabled) {
            if (!enabled || selected?.let { s -> messages.none { it.id == s.id } } == true) {
                selected = null; draft = ""; confirmSend = false
            }
        }
        LaunchedEffect(documentStatus) { documentStatus?.let { status=it; documentStatus=null } }
        LaunchedEffect(permissionStatus) { permissionStatus?.let { status=it;permissionStatus=null } }
        LaunchedEffect(reviewEpoch) {
            // Backgrounding invalidates any open reply/device-action approval; a fresh review is required.
            selected=null;draft="";confirmSend=false;deviceAction=null;transcriptConsent=false
        }
        deviceAction?.let { action ->
            AlertDialog(onDismissRequest={deviceAction=null}, title={Text("Approve this action?",modifier=Modifier.testTag("companion-review-title"))},
                text={Text(DeviceActionRouter.describe(action))},
                confirmButton={Button(modifier=Modifier.testTag("companion-review-approve"),onClick={
                    deviceAction=null
                    focusManager.clearFocus()
                    if (!foreground || stopped || agentPrefs.getBoolean("stopped",false)) status="Inactive or stopped; no action taken."
                    else when(action) {
                        is DeviceAction.Document -> {
                            pendingDocument=action.text
                            runCatching { saveDocument.launch("personal-agent.txt") }.onFailure { pendingDocument=null; status="Document picker unavailable." }
                        }
                        is DeviceAction.Plan -> scope.launch {
                            status=runCatching {
                                withContext(Dispatchers.IO) {
                                    check(!agentPrefs.getBoolean("stopped",false))
                                    val created=System.currentTimeMillis()
                                    val rows=action.steps.mapIndexed { index, step ->
                                        val id=java.util.UUID.randomUUID().toString()
                                        val c=MemoryCrypto.encrypt("${index+1}. $step",id)
                                        AgentEntry(id,"task",created-index,c.bytes,c.nonce)
                                    }
                                    check(!agentPrefs.getBoolean("stopped",false))
                                    LocalMemory.dao(this@MainActivity).addEntries(rows)
                                }
                                "Checklist saved locally. Mark steps done yourself."
                            }.getOrDefault("Checklist save failed.")
                        }
                        else -> status=runCatching {
                            val intent=when(action) {
                                DeviceAction.Settings -> Intent(Settings.ACTION_SETTINGS)
                                DeviceAction.Calculator -> Intent.makeMainSelectorActivity(Intent.ACTION_MAIN,Intent.CATEGORY_APP_CALCULATOR)
                                DeviceAction.Calendar -> Intent.makeMainSelectorActivity(Intent.ACTION_MAIN,Intent.CATEGORY_APP_CALENDAR)
                                is DeviceAction.Event -> Intent(Intent.ACTION_INSERT,CalendarContract.Events.CONTENT_URI).putExtra(CalendarContract.Events.TITLE,action.title)
                                is DeviceAction.Timer -> Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH,action.minutes*60).putExtra(AlarmClock.EXTRA_SKIP_UI,false)
                                is DeviceAction.Maps -> Intent(Intent.ACTION_VIEW,Uri.parse("geo:0,0?q="+Uri.encode(action.location)))
                                is DeviceAction.Browser -> Intent(Intent.ACTION_VIEW,Uri.parse(action.address)).addCategory(Intent.CATEGORY_BROWSABLE)
                                is DeviceAction.Dialer -> CallBridge.dialerIntent(action.number)
                                else -> error("Unsupported")
                            }
                            startActivity(intent)
                            "Approved action handed to Android. Completion in the other app is not confirmed."
                        }.getOrDefault("No compatible app available or action denied.")
                    }
                    command=""
                }) { Text("Approve") }},
                dismissButton={TextButton(modifier=Modifier.testTag("companion-review-cancel"),onClick={deviceAction=null}) { Text("Cancel") }})
        }
        pendingDelete?.let { id ->
            AlertDialog(onDismissRequest={pendingDelete=null},title={Text("Delete this local record?")},confirmButton={
                Button(onClick={pendingDelete=null; scope.launch { runCatching { withContext(Dispatchers.IO) { LocalMemory.dao(this@MainActivity).deleteEntry(id) } }.onFailure { status="Delete failed." } }}) { Text("Delete") }
            },dismissButton={TextButton(onClick={pendingDelete=null}) { Text("Cancel") }})
        }
        if (confirmSend && selected != null) {
            val target = selected!!
            val approvedText = draft
            AlertDialog(onDismissRequest = { confirmSend = false }, title = { Text("Approve this reply?") },
                text = { Text("To: ${target.title}\n\n$approvedText\n\nOnly the exact active notification reply action may be used.") },
                confirmButton = { Button(onClick = {
                    val result = if (foreground && !stopped) NotificationBridge.sendApproved(this, target.id, approvedText) else SendResult.STOPPED
                    status = when (result) {
                        SendResult.DISPATCHED -> "Reply action accepted by Android; delivery is not confirmed."
                        else -> "Reply not dispatched: ${result.name.lowercase().replace('_', ' ')}. Open WhatsApp to reply manually."
                    }
                    selected = null; draft = ""; confirmSend = false
                }) { Text("Approve & send") } }, dismissButton = {
                    TextButton(onClick = { confirmSend = false }) { Text("Cancel") }
                })
        }
        if (confirmErase) {
            AlertDialog(onDismissRequest = { confirmErase = false }, title = { Text("Erase local memory?") },
                text = { Text("Deletes retained messages and reminders from this app. WhatsApp data is untouched.") },
                confirmButton = { Button(onClick = {
                    stopAll()
                    scope.launch {
                        status = if (runCatching { withContext(Dispatchers.IO) { LocalMemory.clear(this@MainActivity) } }.isSuccess)
                            "Local memory and reminders erased." else "Could not erase local memory."
                    }
                    confirmErase = false
                }) { Text("Erase") } }, dismissButton = { TextButton(onClick = { confirmErase = false }) { Text("Cancel") } })
        }

        Scaffold(containerColor = Ink, topBar = {
            Column(Modifier.fillMaxWidth().background(Ink)) {
                TopAppBar(title = { Column { Text("PERSONAL AGENT", fontWeight = FontWeight.ExtraBold, letterSpacing = 2.sp, fontSize = 17.sp)
                Text(voiceStateLabel(), modifier=Modifier.testTag("companion-voice-state"),fontSize = 10.sp, color = if(voiceMuted) Alert else Mint) } },
                actions = {
                    TextButton(modifier=Modifier.testTag("companion-voice-toggle"),enabled=!stopped,onClick={status=toggleVoice()}) { Text(if(voiceMuted) "UNMUTE" else "MUTE") }
                    TextButton(onClick = stopAll, colors = ButtonDefaults.textButtonColors(contentColor = MaterialTheme.colorScheme.error)) { Text("STOP", fontWeight = FontWeight.Bold) }
                },
                    colors = TopAppBarDefaults.topAppBarColors(containerColor = Ink))
                Text(status, modifier=Modifier.fillMaxWidth().padding(horizontal=16.dp, vertical=8.dp)
                    .testTag("companion-status").semantics { liveRegion=LiveRegionMode.Polite },
                    color=Muted, fontSize=13.sp)
            }
        }, bottomBar = {
            NavigationBar(containerColor = Panel) {
                listOf(4,0,1,2,3).forEach { i ->
                    val label=listOf("Inbox","History","Calls","Setup","Agent")[i]
                    NavigationBarItem(modifier=Modifier.testTag("companion-nav-"+label),selected = tab == i, onClick = { if(tab!=i && conversationActive) releaseVoice(); tab = i }, icon = {
                        Text(listOf("✉", "◷", "☎", "⚙", "◈")[i], fontSize = 22.sp)
                    }, label = { Text(label) })
                }
            }
        }) { padding ->
            LazyColumn(Modifier.testTag("companion-list").fillMaxSize().padding(padding).padding(horizontal = 16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp), state=listState, contentPadding = PaddingValues(bottom = 24.dp)) {
                item { StatusPanel(enabled, connected) }
                when (tab) {
                    4 -> {
                        item {
                            WorkspaceHero(stopped,entries.count { it.kind=="task" && !it.done },entries.count { it.kind=="task" && it.done },reminders.count { !it.done })
                            Spacer(Modifier.height(14.dp))
                            Text("How can I help?", fontSize=22.sp,fontWeight=FontWeight.Bold)
                            Text("Local command engine • no cloud or account needed", color=Muted)
                            if(stopped) Button(onClick={agentPrefs.edit().putBoolean("stopped",false).commit(); stopped=false; status="Agent resumed. Other permissions stay disabled."}) { Text("Resume agent") }
                            OutlinedTextField(command,{if(conversationActive) releaseVoice();command=it.take(500); voiceOrigin=null; voiceReview=null},label={Text("Task, note, reminder or device action")},modifier=Modifier.fillMaxWidth().testTag("companion-command"))
                            Text("Try the shortcuts below, then edit the example and review. Sensitive actions are never automatic.",color=Muted,fontSize=12.sp)
                            Text("Optional local voice conversation: up to 3 turns or 90 seconds, with the microphone restarting only after offline playback. Ask time, date, help, status or repeat. Tasks end the session for manual review.",color=Muted,fontSize=12.sp)
                            OutlinedButton(enabled=!stopped&&!voiceMuted&&!conversationActive&&voicePhase==VoicePhase.IDLE,onClick={
                                if(!voiceAllowed()) status="Unmute in the foreground first."
                                else if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED)
                                    microphonePermission.launch(Manifest.permission.RECORD_AUDIO)
                                else startConversation(language,stopAll){status=it}
                            }) { Text("Start limited voice conversation") }
                            if(conversationActive) {
                                Text("CONVERSATION ACTIVE "+conversationCount.toString()+" / 3",color=Mint,fontWeight=FontWeight.Bold)
                                conversationText?.let { Text(it,color=Muted) }
                                Button(onClick={releaseVoice();status="Conversation cancelled; microphone and output released."}) { Text("End conversation") }
                            }
                            OutlinedButton(modifier=Modifier.testTag("companion-speak-command"),enabled=!stopped&&!voiceMuted&&!conversationActive&&voicePhase==VoicePhase.IDLE,onClick={
                                if(!voiceAllowed()) status = "Voice requires a resumed, active agent."
                                else if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) microphonePermission.launch(Manifest.permission.RECORD_AUDIO)
                                else {
                                    discardVoiceReview()
                                    val v=voiceInstance()
                                    v.listen(onText={ text ->
                                        if(!voiceAllowed() || voice !== v) return@listen
                                        if(CommandRouter.parse(text)==LocalCommand.Stop) stopAll()
                                        else {
                                            command=text.take(500)
                                            voiceOrigin=command
                                            voiceReview=VoiceReview.reply(language,CommandRouter.parse(text)!=LocalCommand.Unsupported || DeviceActionRouter.parse(text)!=null)
                                            status="Final voice input recognized. Review before running; no command was executed."
                                        }
                                    },onError={ if (voiceAllowed() && voice === v) status=it },language=language)
                                }
                            }) { Text("Speak command offline") }
                            Row(horizontalArrangement=Arrangement.spacedBy(4.dp)) {
                                TextButton(enabled=!stopped&&!voiceMuted&&InputTurn.canFinish(voicePhase),onClick={
                                    status=if(voice?.finishInput()==true) "Finishing this input turn; waiting for the final result." else "No input turn could be finished."
                                }) { Text("Finish input") }
                                TextButton(enabled=!stopped,onClick={ releaseVoice(); status="Voice cancelled." }) { Text("Cancel voice") }
                            }
                            voiceReview?.let { response ->
                                Text(response,color=Muted,fontSize=13.sp)
                                OutlinedButton(enabled=!stopped&&!voiceMuted&&!conversationActive&&voicePhase==VoicePhase.IDLE,onClick={
                                    if(voiceAllowed()) {
                                        val v=voiceInstance()
                                        v.speak(response,language){ok->if(voiceAllowed()&&voice===v)status=if(ok) "Offline review response spoken." else "Offline speech unavailable."}
                                    }
                                }) { Text("Speak review response") }
                                Text("Local scripted acknowledgment only, not an AI answer or executed task.",color=Muted,fontSize=12.sp)
                            }
                            Button(modifier=Modifier.testTag("companion-run-command"),enabled=!stopped && !conversationActive && command.isNotBlank(), onClick={
                                // Explicit owner execution retires the voice acknowledgment.
                                voiceOrigin=null;voiceReview=null
                                val action=DeviceActionRouter.parse(command)
                                if(action!=null) {
                                    focusManager.clearFocus()
                                    deviceAction=action
                                }
                                else {
                                val parsed=CommandRouter.parse(command)
                                when(parsed) {
                                    LocalCommand.Stop -> stopAll()
                                    LocalCommand.Unsupported -> status="Unsupported or sensitive command. No action taken."
                                    else -> scope.launch {
                                        val outcome=runCatching { withContext(Dispatchers.IO) {
                                            check(!agentPrefs.getBoolean("stopped",false))
                                            when(parsed) {
                                                is LocalCommand.Save -> {
                                                    val id=java.util.UUID.randomUUID().toString()
                                                    val c=MemoryCrypto.encrypt(parsed.text,id)
                                                    LocalMemory.dao(this@MainActivity).addEntry(AgentEntry(id,parsed.kind,System.currentTimeMillis(),c.bytes,c.nonce))
                                                    "Encrypted " + parsed.kind + " saved locally."
                                                }
                                                is LocalCommand.Reminder -> {
                                                    CommunicationTasks.addReminderMinutes(this@MainActivity,parsed.text,parsed.minutes)
                                                    "Reminder scheduled; review in History. Android delivery timing may vary."
                                                }
                                                else -> error("Unrecognized command")
                                            }
                                        } }
                                        status=outcome.getOrElse { "Action failed. No success confirmed." }
                                        if(outcome.isSuccess) command=""
                                    }
                                }
                                }
                            }) { Text("Run / review command") }
                        }
                        item {
                            Text("Quick actions",fontWeight=FontWeight.Bold,fontSize=20.sp)
                            Text("Tap to fill a command; nothing executes until you review.",color=Muted,fontSize=12.sp)
                            Spacer(Modifier.height(8.dp))
                            val shortcuts = listOf(
                                Triple("＋","Task","task: Review weekly goals"),
                                Triple("◷","Reminder","remind 5 minutes to stretch"),
                                Triple("◈","Checklist","plan: Review budget | Draft report"),
                                Triple("▤","Document","export txt: meeting notes"),
                                Triple("▦","Calendar","event: Team meeting"),
                                Triple("◴","Timer","timer 5 minutes"),
                                Triple("⌖","Maps","maps: Gateway of India Mumbai"),
                                Triple("☎","Dialer","dial "),
                                Triple("⟐","Browser","open https://example.com"),
                                Triple("⚙","Settings","open settings"),
                                Triple("＋","Calculator","open calculator"),
                                Triple("◇","Memory","remember: Read daily")
                            )
                            shortcuts.chunked(2).forEach { pair ->
                                Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                                    pair.forEach { (symbol,title,example) ->
                                        OutlinedButton(onClick={command=example; status="Command prepared. Edit it above, then review."; scope.launch { listState.animateScrollToItem(1) }},enabled=!stopped,modifier=Modifier.weight(1f)) {
                                            Text("$symbol  $title",fontSize=13.sp,maxLines=1)
                                        }
                                    }
                                }
                            }
                        }
                        item {
                            Text("Your local records",fontWeight=FontWeight.Bold,fontSize=20.sp)
                            Row(horizontalArrangement=Arrangement.spacedBy(4.dp)) {
                                listOf("All","Open","Done","Notes").forEach { name ->
                                    FilterChip(selected=recordFilter==name,onClick={recordFilter=name},label={Text(name)})
                                }
                            }
                        }
                        val shownEntries=entries.filter { when(recordFilter) { "Open" -> it.kind=="task" && !it.done; "Done" -> it.kind=="task" && it.done; "Notes" -> it.kind!="task"; else -> true } }
                        if(shownEntries.isEmpty()) item { Text("No matching local records. Create a task or memory.",color=Muted) }
                        items(shownEntries,key={it.id}) { entry ->
                            var label by remember(entry.id) { mutableStateOf("") }
                            LaunchedEffect(entry.id) { label=withContext(Dispatchers.IO) { runCatching { MemoryCrypto.decrypt(entry.encrypted,entry.nonce,entry.id) }.getOrDefault("Unavailable") } }
                            Card(colors=CardDefaults.cardColors(containerColor=Panel)) {
                                Column(Modifier.fillMaxWidth().padding(12.dp)) {
                                    Text(entry.kind.uppercase()+if(entry.done) " • DONE" else "",color=Mint,fontSize=12.sp)
                                    Text(label)
                                    Row {
                                        if(entry.kind=="task" && !entry.done) TextButton(onClick={scope.launch { withContext(Dispatchers.IO) { LocalMemory.dao(this@MainActivity).completeEntry(entry.id) } }}) { Text("Mark done") }
                                        TextButton(onClick={pendingDelete=entry.id}) { Text("Delete") }
                                    }
                                }
                            }
                        }
                    }
                    0 -> {
                        item {
                            Text("Priority inbox", fontSize = 26.sp, fontWeight = FontWeight.Bold)
                            Text("Permitted notification excerpts only. No full chat access.", color = Muted)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                ReplyLanguage.entries.forEach { l ->
                                    FilterChip(selected = l == language, onClick = {
                                        language = l
                                        selected?.let { draft = DraftAssistant.assess(it.text, it.title, l).draft.orEmpty() }
                                    }, label = { Text(l.name.lowercase().replaceFirstChar { it.uppercase() }) })
                                }
                            }
                            Text("Offline rule-based drafts • explicit approval only", color = Mint, fontSize = 12.sp)
                        }
                        if (messages.isEmpty()) item { EmptyCard("No permitted messages yet", "Enable monitoring in Setup. Only new, identifiable WhatsApp notifications can appear.") }
                        items(messages.sortedByDescending { it.allowed && DraftAssistant.assess(it.text, it.title).priority == MessagePriority.HIGH }, key = { it.id }) { m ->
                            val a = DraftAssistant.assess(m.text, m.title, language)
                            Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
                                Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text(m.title, fontWeight = FontWeight.Bold)
                                    Text(if (m.allowed) "${a.category.name} · ${a.priority.name} priority" else "Contact not yet allowed", color = if (a.priority == MessagePriority.HIGH) Alert else Mint, fontSize = 12.sp)
                                    if (!m.allowed) {
                                        Text("Allow this exact conversation? Its current message text is not retained.", color = Muted)
                                        Button(onClick = {
                                            NotificationBridge.allowConversation(this@MainActivity, m.conversationId, true)
                                            status = "Contact allowed. Wait for a new notification from this conversation."
                                        }) { Text("Allow future messages") }
                                    } else {
                                        Text(m.text, color = Color(0xFFE8F3F2))
                                        Text(if (m.canReply) "Reply action available while notification remains active" else "No supported direct reply action; use WhatsApp", color = Muted, fontSize = 12.sp)
                                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                            Button(onClick = { openMessage(m) }) { Text("Review draft") }
                                            OutlinedButton(onClick = {
                                                NotificationBridge.allowConversation(this@MainActivity, m.conversationId, false)
                                                scope.launch { withContext(Dispatchers.IO) { LocalMemory.clearConversation(this@MainActivity, m.conversationId) } }
                                                status = "Conversation access revoked."
                                            }) { Text("Revoke") }
                                        }
                                    }
                                }
                            }
                        }
                        selected?.let { m -> item {
                            Card(colors = CardDefaults.cardColors(containerColor = Panel)) {
                                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                    Text("Draft for ${m.title}", fontWeight = FontWeight.Bold)
                                    OutlinedTextField(draft, { draft = it.take(1000) }, label = { Text("Edit reply") }, modifier = Modifier.fillMaxWidth())
                                    val a = DraftAssistant.assess(m.text, m.title, language)
                                    a.followUp?.let { Text(it, color = Muted) }
                                    Button(onClick = { confirmSend = true }, enabled = enabled && m.canReply && draft.isNotBlank() && !DraftAssistant.isSensitive(draft)) { Text("Review before sending") }
                                    OutlinedButton(onClick = {
                                        scope.launch {
                                            val result = runCatching { withContext(Dispatchers.IO) { CommunicationTasks.addReminder(this@MainActivity, a.followUp ?: "Review communication", 1) } }
                                            tasksEnabled = CommunicationTasks.enabled(this@MainActivity)
                                            status = if (result.isSuccess) "Follow-up planned in about one hour." else "Reminder not created."
                                        }
                                    }) { Text("Add 1-hour follow-up") }
                                }
                            }
                        } }
                    }
                    1 -> {
                        item {
                            Text("Local memory", fontSize = 26.sp, fontWeight = FontWeight.Bold)
                            Text("AES-GCM encrypted message bodies; 30-day retention. Timestamps and priority flags remain metadata.", color = Muted)
                            Button(onClick = getSummary) { Text("Review last 24 hours") }
                            summary?.let { Text("${it.first} retained messages · ${it.second} prioritized", color = Mint) }
                        }
                        if (memory.isEmpty()) item { EmptyCard("No retained messages", "Memory is opt-in; no imported WhatsApp history.") }
                        items(memory, key = { it.id }) { record ->
                            var content by remember(record.id) { mutableStateOf<String?>(null) }
                            Card(colors = CardDefaults.cardColors(containerColor = Panel)) {
                                Column(Modifier.padding(16.dp)) {
                                    Text(if (record.highPriority) "Priority message" else "Message", fontWeight = FontWeight.Bold)
                                    Text(DateFormat.getDateTimeInstance().format(Date(record.recordedAt)), color = Muted, fontSize = 12.sp)
                                    TextButton(onClick = {
                                        if (content != null) content = null else scope.launch {
                                            content = runCatching { withContext(Dispatchers.IO) {
                                                val obj = JSONObject(MemoryCrypto.decrypt(record.encrypted, record.nonce, record.id))
                                                obj.getString("sender") + "\n" + obj.getString("text")
                                            } }.getOrNull() ?: "Unable to decrypt this record."
                                        }
                                    }) { Text(if (content == null) "Reveal locally" else "Hide") }
                                    content?.let { Text(it) }
                                }
                            }
                        }
                        item { Text("Follow-up reminders", fontWeight = FontWeight.Bold, fontSize = 20.sp) }
                        if (reminders.isEmpty()) item { Text("No follow-ups created.", color = Muted) }
                        items(reminders, key = { it.id }) { r ->
                            var label by remember(r.id) { mutableStateOf<String?>(null) }
                            LaunchedEffect(r.id) { label = runCatching { withContext(Dispatchers.IO) { MemoryCrypto.decrypt(r.encrypted, r.nonce, r.id) } }.getOrNull() }
                            Card(colors = CardDefaults.cardColors(containerColor = Panel)) {
                                Column(Modifier.padding(16.dp)) {
                                    Text(label ?: "Encrypted follow-up")
                                    Text(DateFormat.getDateTimeInstance().format(Date(r.dueAt)), color = Muted)
                                    TextButton(enabled = !r.done, onClick = {
                                        CommunicationTasks.cancelReminder(this@MainActivity, r.id)
                                        scope.launch { withContext(Dispatchers.IO) { LocalMemory.dao(this@MainActivity).completeReminder(r.id) } }
                                    }) { Text(if (r.done) "Completed" else "Mark complete") }
                                }
                            }
                        }
                    }
                    2 -> {
                        item {
                            Text("Call insights", fontSize = 26.sp, fontWeight = FontWeight.Bold)
                            Text("Call screening observes supported Telecom events and allows every call. No live call audio, call recording or automated answering.", color = Muted)
                            Text(if (CallBridge.hasRole(this@MainActivity)) "Call screening role granted" else "Call screening role not granted", color = Mint)
                            Text("Missed calls appear only from supported notification categories. No full call history.", color = Muted)
                        }
                        if (calls.isEmpty()) item { EmptyCard("No observed call events", "Opt in and grant the call-screening role from Setup.") }
                        items(calls) { call ->
                            Card(colors = CardDefaults.cardColors(containerColor = Panel)) {
                                Column(Modifier.padding(16.dp)) {
                                    Text(call.kind.name.replace('_', ' '), fontWeight = FontWeight.Bold)
                                    Text(call.advisory, color = if (call.potentialSpam) Alert else Muted)
                                    Text(DateFormat.getDateTimeInstance().format(Date(call.atMillis)), fontSize = 12.sp)
                                }
                            }
                        }
                    }
                    3 -> {
                        item { Text("Privacy & permissions", fontSize = 26.sp, fontWeight = FontWeight.Bold) }
                        item {
                            SettingCard("1 · Notification access", "Android's notification access is broad. This app filters to supported personal WhatsApp messages and permitted missed-call signals. Grant in system Settings, then explicitly enable monitoring.") {
                                Button(onClick = { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }) { Text("Open notification settings") }
                                Text(if(listenerGranted) "System notification-listener access granted; monitoring is separate consent." else "System notification-listener access not granted. Monitoring stays off.")
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text("Monitor notifications", Modifier.weight(1f))
                                    Switch(enabled, enabled = !stopped && listenerGranted, onCheckedChange = {
                                        enabled = NotificationBridge.setEnabled(this@MainActivity, it)
                                        if(!CallBridge.routeAvailable(this@MainActivity)) { CallBridge.setEnabled(this@MainActivity,false); callEnabled=false }
                                        status=if(enabled) "Notification monitoring enabled by owner." else "Notification monitoring off or unavailable."
                                    })
                                }
                                OutlinedButton(onClick = {
                                    NotificationBridge.revokeAllConversations(this@MainActivity)
                                    enabled = false; selected = null; draft = ""; confirmSend = false
                                    if(!CallBridge.routeAvailable(this@MainActivity)) { CallBridge.setEnabled(this@MainActivity,false); callEnabled=false }
                                    status = "All conversation permissions revoked. Retained encrypted records can be erased separately."
                                }) { Text("Revoke all conversation permissions") }
                            }
                        }
                        item {
                            SettingCard("2 · Encrypted local memory", "Disabled by default. Only allowed conversations with safe content are stored. Data remains on device; no cloud.") {
                                Row(verticalAlignment = Alignment.CenterVertically) { Text("Retain permitted messages", Modifier.weight(1f)); Switch(rememberMessages, enabled = !stopped, onCheckedChange = { LocalMemory.setEnabled(this@MainActivity, it); rememberMessages = it }) }
                                OutlinedButton(onClick = { confirmErase = true }) { Text("Erase memory & reminders") }
                            }
                        }
                        item {
                            SettingCard("3 · Call screening", "Requires user-chosen Android call-screening role. Does not replace the phone dialer. No calls are blocked.") {
                                Button(modifier=Modifier.testTag("companion-screening-request"),enabled = !stopped, onClick = { CallBridge.roleRequest(this@MainActivity)?.let { roleRequest.launch(it) } ?: run { status = "Screening role unavailable or already held." } }) { Text("Request screening role") }
                                Text(if(CallBridge.routeAvailable(this@MainActivity)) "Supported route available; observation needs your consent." else "No permitted screening or notification route; call observation remains off.")
                                Row(verticalAlignment = Alignment.CenterVertically) { Text("Observe supported calls", Modifier.weight(1f)); Switch(callEnabled, enabled = !stopped && CallBridge.routeAvailable(this@MainActivity), onCheckedChange = { callEnabled=CallBridge.setEnabled(this@MainActivity, it); status=if(callEnabled) "Call metadata observation enabled." else "Call observation off or unavailable." }) }
                            }
                        }
                        item {
                            SettingCard("4 · Daily reminders", "Approximately every 24 hours; Android may defer WorkManager while idle. Requires notification permission.") {
                                if (Build.VERSION.SDK_INT >= 33) OutlinedButton(enabled=!stopped, onClick = { notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS) }) { Text("Grant notification permission") }
                                Text(if(notificationDeliveryGranted) "Notification delivery granted." else "Notifications are disabled; no review will be scheduled.")
                                Button(onClick = {
                                    summaryScheduling=true
                                    scope.launch {
                                        val accepted=runCatching { withContext(Dispatchers.IO) { CommunicationTasks.scheduleSummary(this@MainActivity) } }.isSuccess
                                        summaryScheduling=false
                                        tasksEnabled=CommunicationTasks.enabled(this@MainActivity)
                                        status=if(accepted && tasksEnabled) "Daily review worker scheduled; actual OS delivery not yet confirmed." else "Daily review not scheduled; permission or enqueue failed."
                                    }
                                }, enabled = rememberMessages && !stopped && notificationDeliveryGranted && !summaryScheduling) { Text("Schedule daily review") }
                                if (tasksEnabled) TextButton(onClick = { CommunicationTasks.setEnabled(this@MainActivity, false); tasksEnabled = false; status = "Scheduled reminders paused." }) { Text("Pause reminders") }
                            }
                        }
                        item {
                            SettingCard("5 · Voice • on device only", "Muted when the app starts, loses focus or stops. Unmute does not start the mic; press a separate one-shot action. Device speech model must be installed.") {
                                Text(voiceStateLabel())
                                OutlinedButton(enabled=!stopped,onClick={status=toggleVoice()}) { Text(if(voiceMuted) "Enable one-shot voice controls" else "Mute and release voice") }
                                Button(enabled = !stopped && !voiceMuted && !conversationActive && voicePhase==VoicePhase.IDLE, onClick = {
                                    if (!voiceAllowed()) status = "Voice requires a resumed, active agent."
                                    else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                                        microphonePermission.launch(Manifest.permission.RECORD_AUDIO)
                                    } else {
                                        val v = voiceInstance()
                                        v.listen(onText = { text ->
                                            if (!voiceAllowed() || voice !== v) return@listen
                                            when (parseVoiceCommand(text)) {
                                                VoiceCommand.STOP -> stopAll()
                                                VoiceCommand.SUMMARIZE -> getSummary()
                                                VoiceCommand.OPEN_INBOX -> tab = 0
                                                VoiceCommand.UNKNOWN -> status = "Command not supported. Say stop, summary or open inbox."
                                            }
                                        }, onError = { if (voiceAllowed() && voice === v) status = it }, language = language)
                                    }
                                }) { Text("Start offline voice command") }
                                OutlinedButton(enabled = !stopped && !voiceMuted && !conversationActive && voicePhase==VoicePhase.IDLE, onClick = {
                                    if (!voiceAllowed()) status = "Voice requires a resumed, active agent."
                                    else {
                                        val v = voiceInstance()
                                        v.speak("Personal communicator is ready for review.", language) { ok ->
                                            if (voiceAllowed() && voice === v) status = if (ok) "Offline speech completed." else "Offline voice unavailable."
                                        }
                                    }
                                }) { Text("Test offline TTS") }
                                TextButton(enabled=!stopped&&!voiceMuted&&InputTurn.canFinish(voicePhase),onClick={
                                    status=if(voice?.finishInput()==true) "Finishing input; waiting for final recognition." else "No active input to finish."
                                }) { Text("Finish input") }
                                TextButton(enabled = !stopped, onClick = { releaseVoice(); status = "Voice cancelled." }) { Text("Cancel voice") }
                            }
                        }
                        item {
                            SettingCard("6 · Private note and transcript", "Import existing plain UTF-8 text only, up to 32 KiB / 8,000 characters, or dictate one short on-device voice note. No meeting/call recording, audio file capture, transcription server or automatic action. Review before encrypted local saving.") {
                                Row(verticalAlignment=Alignment.CenterVertically) {
                                    Checkbox(checked=transcriptConsent,enabled=!stopped&&!transcriptSaving,onCheckedChange={transcriptConsent=it})
                                    Text("I have permission to use this note or transcript and will review it before saving.")
                                }
                                Text(transcriptStatus)
                                if(transcriptImporting) TextButton(onClick={discardTranscript()}) { Text("Cancel import") }
                                OutlinedButton(enabled=transcriptConsent&&!stopped&&!transcriptSaving&&!transcriptImporting,onClick={chooseTranscript(transcriptConsent)}) { Text("Choose existing text transcript") }
                                OutlinedButton(enabled=transcriptConsent&&!stopped&&!transcriptSaving&&!transcriptImporting&&!voiceMuted&&!conversationActive&&voicePhase==VoicePhase.IDLE,onClick={
                                    if(!voiceAllowed()) transcriptStatus="Unmute in the foreground before speaking."
                                    else if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) microphonePermission.launch(Manifest.permission.RECORD_AUDIO)
                                    else {
                                        val v=voiceInstance()
                                        val generation=++transcriptGeneration
                                        transcriptDraft=null
                                        transcriptStatus="One short on-device dictation requested. No audio file retained."
                                        v.listen(onText={ text ->
                                            if(voiceAllowed()&&voice===v&&generation==transcriptGeneration&&transcriptConsent) {
                                                transcriptDraft=runCatching { TranscriptImport.dictate(text) }.getOrNull()
                                                transcriptStatus=if(transcriptDraft!=null) "Dictated text ready for review. No command executed." else "Unsafe or unsupported dictated text."
                                            }
                                        },onError={if(voiceAllowed()&&voice===v) transcriptStatus=it},language=language)
                                    }
                                }) { Text("Dictate short offline note") }
                                transcriptDraft?.let { draft ->
                                    Text(draft.source.label,fontWeight=FontWeight.Bold)
                                    Text(draft.text)
                                    Button(enabled=transcriptConsent&&!stopped&&!transcriptSaving,onClick={saveTranscript(transcriptConsent)}) { Text("Approve & save encrypted note") }
                                    TextButton(onClick={discardTranscript()}) { Text("Discard draft") }
                                }
                                if(transcriptSaving) Text("Saving approved note locally; wait for confirmation.")
                            }
                        }
                        item { key(pairingEpoch) { PhonePairingPanel(phonePairing,stopped,::choosePairingQr,qrData,qrStatus,{qrData=null;qrStatus=null}) } }
                        item { EmptyCard("Integration status", "Rule-based draft engine enabled. Llama.cpp, Sherpa-ONNX, desktop Ollama, WebRTC and official WhatsApp Business Calling are not integrated in this build. SIM and personal WhatsApp call audio are restricted.") }
                    }
                }
            }
        }
    }
}
@Composable private fun StatusPanel(enabled: Boolean, connected: Boolean) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(if (enabled && connected) "● MONITORING ON" else "● MONITORING PAUSED", color = if (enabled && connected) Mint else Alert, fontWeight = FontWeight.Bold, fontSize = 12.sp)
        }
    }
}
@Composable private fun EmptyCard(title: String, detail: String) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel)) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) { Text(title, fontWeight = FontWeight.SemiBold); Spacer(Modifier.height(6.dp)); Text(detail, color = Muted) }
    }
}
@Composable private fun SettingCard(title: String, detail: String, content: @Composable ColumnScope.() -> Unit) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, fontWeight = FontWeight.Bold, fontSize = 17.sp); Text(detail, color = Muted); content()
        }
    }
}

@Composable private fun WorkspaceHero(stopped:Boolean, open:Int, done:Int, reminders:Int) {
    Card(shape=RoundedCornerShape(24.dp),colors=CardDefaults.cardColors(containerColor=Panel)) {
        Column(Modifier.fillMaxWidth().background(Brush.linearGradient(listOf(Color(0xFF173B38),Color(0xFF13272C)))).padding(18.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
            Text(if(stopped) "● PAUSED" else "● ON-DEVICE WORKSPACE",color=if(stopped) Alert else Mint,fontSize=12.sp,fontWeight=FontWeight.Bold,letterSpacing=1.sp)
            Text("Your day, in focus",fontSize=30.sp,fontWeight=FontWeight.ExtraBold)
            Text("Plan, remember and open tools. You stay in control.",color=Muted,fontSize=14.sp)
            Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                listOf(open to "Open tasks",done to "Done",reminders to "Reminders").forEach { (value,label) ->
                    Column(Modifier.weight(1f).background(Color(0x332ECF9D),RoundedCornerShape(14.dp)).padding(10.dp)) {
                        Text(value.toString(),fontSize=22.sp,fontWeight=FontWeight.Bold,color=Mint)
                        Text(label,fontSize=11.sp,color=Muted)
                    }
                }
            }
            if(open+done>0) LinearProgressIndicator(progress={ done.toFloat()/(open+done) },modifier=Modifier.fillMaxWidth(),color=Mint,trackColor=Panel)
        }
    }
}
