# v0.8 Android explicit scoped sync and permission acceptance

Base: published v0.7 candidate source 771a9af93490bd3eed8b3281ed2c9c06c12c52d1.
This extension preserves the private USB/TLS pairing protocol and exact individual
read operations documented in PHONE_PAIRING_ACCEPTANCE.md. The candidate package is separately scoped as com.aman.personalagent.candidate.v08,
label Personal Agent Candidate v0.8, versionCode 8 and versionName 0.8.0-candidate.
Stable com.aman.personalagent and v0.7 com.aman.personalagent.candidate are untouched.
Install only the v0.8 side-by-side APK; do not uninstall either older package.

## Scope

- A paired phone user must manually select one to five specific previously granted
  status, one-conversation, one-job, or one-activity-metadata scope(s) and tap
  Sync selected scopes once. No wildcard grants, new resources, message writing,
  phone-to-desktop uploads, background polls or automatic notification feed.
- The new fixed /api/phone/sync/challenge and /api/phone/sync/execute paths use
  the existing pinned TLS and AndroidKeyStore identity. The exact sorted batch
  and optional per-operation cursor are bound into canonical signed bytes.
  Existing v0.7 pair/challenge/execute paths remain available for individual
  reads; the client never silently falls back or repeats a denied request.
- The phone validates response batch order, exact operation, bounded payload,
  changed flag, cursor and exact result schema before displaying anything new.
  Unchanged rows must carry the exact prior cursor and null content, and may
  reuse only the corresponding retained snapshot. A malformed/oversized/
  unauthorized/expired/STOP result clears the transient data and advances no
  cursor. Sync response cap 512 KiB; individual response cap 128 KiB.
- Selected cursors and snapshots are Compose memory only. Clear, cancellation,
  STOP, leaving focus/background and grant removal discard them; no Room,
  SharedPreferences, file or user notification stores synced content. If an
  already sent request completes on the desktop after cancellation, its local
  result is discarded and not retried.
- Notification access now requires actual Android listener permission for this
  exact app/service, separate monitoring consent and non-STOP. Revoked permission
  clears pending notifications and disables the opt-in on resume. A user-chosen
  screening role or already permitted notification route plus independent
  consent is required for call metadata observation. The app still never
  answers, places, records, blocks or silences calls.
- Microphone permission callback reports granted/denied but never starts
  recognition. The owner must explicitly tap again. Notification permission
  denial pauses existing scheduled work without deleting retained records.
  Summary enqueue is acknowledged by WorkManager before the app reports it
  scheduled; actual notification delivery is not claimed. No reminder is posted
  when current OS notification delivery is disabled.
- Backgrounding releases the existing speech and pairing sessions and invalidates
  open reply and device-action review dialogs. A fresh owner review is required
  thereafter. The existing approved Android document picker retains its own
  explicit export flow, and STOP still clears pending document data.

## Actual evidence

On December 30, 2026, Windows adb devices -l was executed twice and the list
contained no physical or emulator devices. No device install, ADB reverse,
permission grant, notification read, microphone recording, real call or personal
data access was performed. A previously existing PersonalComm_API36 AVD was
identified by its configuration name; it was left untouched. The laptop
initially had about 1.17 GiB available RAM, later only about 594 MiB available
RAM; launching a disposable API 36 emulator while other builds were active
would risk exhausting memory. C drive free space approximately 94.78 GiB.
No emulator was booted, cloned, reset or wiped.

Actual offline Gradle command
gradlew.bat testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest
--offline failed before starting Gradle: JAVA_HOME unset and no Java command
in PATH. Seven additional JVM regression tests (signed batch canonical bytes,
strict scopes/limits, exact cursor reuse and full-batch validation, actual
permission policy matrices permission callback state, and STOP/resume stale reminder enqueue epoch) and one Android
instrumentation test (STOP prevents single/batch transport) were added.
Local execution was blocked; source inspection/static checks only.

The server team independently verified its TLS batch tests, not the Android
client's actual Keystore/TLS/USB execution. Hosted Android CI must build and
run JVM tests and compile instrumentation. Physical device acceptance, or a
separately isolated emulator test clearly labeled as such, remains outstanding.

## Device-only acceptance checklist

Use an authorized test phone and a verified side-by-side candidate APK:
confirm package ID/version/signer, and do not uninstall or modify stable.
Use synthetic fixture conversations, jobs and activity metadata only; do not
grant broad notifications or microphone permission unless explicitly authorized
for the relevant isolated device test.

1. On a fresh candidate, deny notification-listener, microphone, notification
   posting and call-screening permissions. Confirm no monitoring, recording,
   reminders or call observation enabled. Grant each only through system UI,
   confirm grant does not automatically activate monitoring or speech.
2. Start one consented on-device/offline voice command and press Home, lock or
   STOP: verify microphone indicator off, late text rejected, no action dispatched;
   test TTS cancellation with fixed non-sensitive phrase. Do not record a call.
3. Review synthetic dialer-only intent; background the app before approval;
   resume and verify stale approval dismissed. Repeat with synthetic reply
   fixture (no actual WhatsApp send). Individual Android platform tests require
   a consenting separate fixture, not real HR/customer/personal notification data.
4. Complete the phone pairing flow with exact trusted certificate SHA-256 and
   non-exportable P-256 key; verify TLS pin/expiry mismatch denied. Test
   individually granted status/session/job/activity reads and forbidden
   adjacent resources.
5. Select exact scopes and manually press Sync selected scopes once. Verify
   initial changed rows, repeated unchanged cursor return, status/job fixture
   change, selected subset only, no background calls. Test invalid/expired
   challenge, replay, split route, STOP, server revoke, oversize and interruption.
   Clear memory after each and verify no stale data/cursor displayed on resume.
6. Remove USB reverse after acceptance, revoke synthetic device grant and
   delete local test identity. Keep the existing stable installation intact.
