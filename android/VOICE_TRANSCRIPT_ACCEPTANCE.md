# v0.9 Android voice consent and private transcript acceptance

Base: v0.8 integrated candidate 3737ab52766500a81c4ecc58d56032f20b70cb91.
New side-by-side debug package: com.aman.personalagent.candidate.v09,
label Personal Agent Candidate v0.9, versionCode 9 and versionName
0.9.0-candidate. Stable, v0.7 candidate and v0.8 candidate are not installed,
removed, upgraded or modified by this source change.

## Foreground voice contract

Voice starts visibly MUTED and returns to muted on focus loss, background,
STOP, denied microphone permission or output focus interruption. Turning
voice controls on does not automatically start a microphone or speech output.
A second explicit user press starts a single bounded on-device SpeechRecognizer
request, short dictated note or fixed offline TTS test. The provider also checks
foreground consent independently of button state, and blocks concurrent speech
operations. Speech recognition remains Android 31+ on-device provider only;
no online recognizer fallback, hidden recording, call capture or audio file
storage. No direct call or WhatsApp message is started by this feature.
A provider-availability probe does not prove voice/language-model availability or
successful speech recognition.

UI phase labels indicate the local request state: ready, listen requested,
preparing offline speech or provider start callback for speaking. They are not
proof of actual microphone/audio output without device testing. STT checks
RECORD_AUDIO permission and the actual normal Android audio mode, and refuses
or discards callbacks when consent/permission goes away. TTS uses an installed
offline voice, normal audio mode and transient audio focus with assistant/speech
attributes. Focus loss (including transient or duck) stops/invalidates playback;
nothing auto-resumes. Recognition and output have a 15s limit.

## Consent-based private notes

Setup > Private note and transcript provides two narrow workflows:

- Select an existing plain UTF-8 text transcript via Android's user-controlled
  content picker, after confirming permission to use it. The app reads only
  that chosen content URI, within 32 KiB / 8,000 character limits; no arbitrary
  paths or broad file permissions, no audio decoding/transcription service.
  Reject malformed UTF-8, sensitive patterns/links/codes and hidden controls;
  cancellation/STOP invalidates the import and discards a late result.
- With voice explicitly unmuted and separate note consent, request one short
  on-device dictated note. The text is only a draft (maximum 500 chars), not
  interpreted as a command, even if a phrase resembles an instruction.

Review the exact text and reconfirm note consent after any app interruption
before pressing Approve & save encrypted note. Only that explicit save encrypts
the content with AndroidKeyStore AES-GCM and writes an existing Room note record.
A pending draft can be discarded. STOP and background invalidate pending
imports/previews; a database insert already started after explicit approval
may complete atomically, and the app reports save only after Room returns
success. Existing text/audio contents are not uploaded, logged or synced.

This is existing-transcript import and short explicit offline dictation, not
meeting recording, SIM or WhatsApp call audio access, live meeting capture,
always-on microphone, or a full offline model/transcription engine.

## Local and CI acceptance evidence

Actual Windows ADB check returned an empty authorized device list. Free memory
was approximately 1.2 GiB; existing AVD untouched, no emulator boot, no phone
installation, no microphone, call, message or personal-data access. The actual
offline Gradle invocation testDebugUnitTest lintDebug assembleDebug
assembleDebugAndroidTest failed before Gradle because JAVA_HOME is unset and
Java is not on PATH. No local Android compilation, physical or emulator test
pass is claimed.

Four JVM source regression tests cover explicit mute consent combinations,
bounded UTF-8 parsing and sensitive/control rejection, and dictated text never
being interpreted as a command. Four added Android instrumentation tests cover:
1. muted actual Android voice wrapper refuses provider start and rejects output;
2. platform on-device recognizer API availability probe, without listening;
3. actual denied Android notification-posting permission blocks reminder and
   notification-listener consent gates on a fresh disposable candidate;
4. explicit fixture grant and actual Android NotificationManager posting of
   one app-owned, synthetic low-importance notification and active receipt;
   notification/channel cleaned up in finally. No other apps' notifications
   are read, no notification-listener role requested.

The last two tests are **ONLY enabled** with the explicit instrumentation argument
personalAgentFixtureOnly=true, API 33+, emulator hardware/product fingerprint
and exact v0.9 candidate package. Never pass this flag to a physical phone.
They do not request microphone, broad notification listener, call log, or call
permissions. Fresh posting denial is not claimed if a runner has already granted
the permission; the denial test skips honestly in that case. Earlier candidate
Keystore/STOP/dialer-only instrumentation remains in the suite.

On disposable hosted Android API 36 emulator with the isolated v0.9 candidate:

    ./gradlew testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest
    ./gradlew connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.personalAgentFixtureOnly=true

Collect actual XML results and distinguish any provider-unavailable or skipped
tests. The emulator tests verify only applicable platform fixtures, not physical
phone, actual microphone input, live offline TTS sound, OS call-screening role
or call audio.

## Physical owner-authorized acceptance still required

1. Verify APK application ID, code/version, signer and side-by-side installation
   on an authorized physical phone; never uninstall another package.
2. Deny microphone permission; check voice remains muted and no input starts.
   Grant only after explicit tap, then separately unmute and begin one short
   on-device command with the phone's eligible offline recognizer. Verify
   permission prompts, state labels, Android microphone indicator, actual
   provider result and cancellation on Mute/STOP/Home/lock.
3. Test offline TTS with an installed offline voice; interrupt on mute, focus
   loss, STOP and permitted audio focus transition. Use a fixed harmless phrase.
   Do not place a real call or test recording one.
4. Test one synthetic voice note and one owner-provided, non-sensitive plain
   text transcript: import/review/cancel/save, verify encrypted local History
   entry and no hidden storage/auto action. Deny unsafe/oversize inputs.
5. Check phone pairing/sync and exact scope STOP/revocation in the private
   authorized USB setup, only synthetic data; no personal notifications.
6. Check call-screening role and dialer-only Intent behavior without placing
   a real call. No live call audio access.
