# v0.10 Android → laptop: exact encrypted memory task

Base: verified v0.9 9964a0e5047a3ef3344e42af7ef3aaa00f5752aa.
Candidate package com.aman.personalagent.candidate.v10, versionCode 10,
versionName 0.10.0-candidate. The stable and v0.7–v0.9 candidate installations
are not modified by this source change.

## Owner-authorized task, not general execution

The private USB link retains its fixed HTTPS 127.0.0.1:18787 address, exact
certificate SHA-256/host validation, P-256 AndroidKeyStore device identity,
short-lived nonce proofs, STOP and revocation checks. It does not use a public
API, LAN, cloud relay, phone owner token, arbitrary browser, shell or terminal.

The laptop owner checks the phone's exact fingerprint, then optionally enters
one literal non-sensitive single-line memory text (up to 500 characters) in
the pairing form. They explicitly confirm that text and authorize the grant
memory.submit:<SHA-256 UTF-8 digest>. The server independently validates the
exact owner text and hash before issuing an offer. An owner cannot authorize a
hash-only mutation through that endpoint. The offer contains only the digest
scope, not the approved text. On the phone, the owner re-enters the same exact
text, sees whether the digest matches, explicitly confirms and presses Submit
approved memory once. Only the fixed local Engine remember transaction is
called. The content is literal data, never passed to command parsing, LLM,
arbitrary tool invocation, note-file creation, external actions or workflows.

The "remember" task is chosen deliberately because existing "note" writes a
plaintext file; here the task payload and memory row are encrypted under the
laptop's existing local Engine key. The transaction verifies an exact decrypted
readback of the ciphertext before recording a completed receipt. It preserves
the spent grant and a failed status if readback is not verified, rolling back
partial memory/task action state with a database savepoint.

## Signed protocol

Read grants and prior v0.9 read/sync transports remain unchanged. Exactly one
memory mutation grant per owner-confirmed device offer is allowed, in addition
to explicitly scoped reads. The task submission and status APIs are separate:

- POST /api/phone/task/challenge, fields device_id, scope, text. Validates live
  device grant and exact submitted digest, then issues short-lived challenge.
- POST /api/phone/task/execute, fields device_id, challenge_id, signature, text.
  Verifies exact one-use signature, digest and live grant in transaction.
- POST /api/phone/task/status/challenge, fields device_id, scope.
- POST /api/phone/task/status/execute, fields device_id, challenge_id, signature.

Signed canonical payload binds protocol personal-agent-phone/v1, kind
task-submit or task-status, device ID, challenge ID, digest scope, certificate
pin, nonce, UTC expiry. Distinct markers prevent a read, sync, task-status or
task-submit proof from being used in another operation. The owner token is never
sent to phone. Scope and text are compared again before the engine executes.

The response is authenticated by the pinned TLS channel and reports a task ID,
actual task status, hash and exact encrypted-readback verification flag, never raw
memory text or another task's data. Status can be queried for that same device
and digest grant even if the submit response was lost; other devices cannot read
that receipt even if separately granted the same text. The one-use persisted
device+scope row prevents re-execution through a second freshly signed challenge.
Replayed nonce, changed text, wrong key, expired grant, STOP and revocation
are refused. A task already approved and committed before STOP is not rolled back.
Revocation/STOP do not delete already-created local memories; the owner can
manage their memory separately. Keep the prior grant status rather than
automatically retrying a lost request. Device restart/pin rotation requires a
new verified enrollment as before.

## Verified evidence on physical Windows laptop

Local real TLS phone bridge tests used an isolated temporary database, ephemeral
test port and synthetic P-256 signatures with actual TLS certificate pinning,
not the Android runtime or production data. All 15 phone bridge tests passed,
including four new remote-memory tests:
- exact approved digest, actual encrypted Engine task and decrypted exact
  readback; status only own device; signature/text/route substitution denied;
- owner exact-text confirmation, nonce expiry, STOP and revoke before execute;
- concurrent different valid nonces can produce only one task and memory;
- wrong-readback injected failure rolls back partial memory, stores failed
  receipt and spends the grant.

Existing 11 TLS/read/sync/disabled tests passed as well. The owner web pairing
component TypeScript check passed. The runner rejected a non-emulator serial
before ADB access. These are backend and owner UI evidence only.

Physical ADB independently returned zero authorized devices; local Java is not
available, so no local Android compilation or physical-device acceptance claim.
No authorized ADB reverse, phone app install, call, screen, microphone or personal
data access was performed. Existing laptop emulator was not launched.

## Actual disposable hosted emulator acceptance

Normal hosted instrumentation compiles/runs prior Android fixture suite and
skips the new two-phase remote-only test methods without a dedicated flag.
The CI emulator job then verifies the signatures/application ID of the exact
just-built candidate and instrumentation APKs, reinstalls only both into the
fresh isolated emulator, and invokes the guarded fixture runner:

    python desktop/android_remote_task_fixture.py \
      --serial emulator-5554 --confirm-disposable-fixture \
      --evidence android-remote-task-evidence.json

The emulator-only runner rejects non-emulator/unauthorized serials, checks the
v0.10 package and test package, refuses replacing existing reverse mappings, and
first generates a real AndroidKeyStore P-256 public key in instrumentation
(fixtures only). The host starts a private isolated TLS bridge on loopback
18787, owner API runs in-process using its own token and creates exact synthetic
memory grant. It passes only the signed offer and independently obtained cert
pin to the explicitly flagged second emulator test, and creates a private ADB
reverse only for that emulator. The actual Android client pairs, checks
not-submitted status, submits exact task once, reads same own status and rejects
repeat/different text. Host verifies encrypted Engine DB row and exact decrypted
readback, completed task and one submission; then removes reverse mapping,
destroys temporary host data and deletes the isolated device identity.
Sanitized JSON receipt evidence is uploaded alongside existing instrumentation
reports. Until that CI completes, actual Android-emulator protocol acceptance is
NOT VERIFIED. Even a passing emulator test does not prove physical Android USB
pairing, hardware-backed Keystore, physical STT/TTS or live calls.

Physical user acceptance requires the actual authorized phone, verified
side-by-side v0.10 package/signature, owner fingerprint/cert comparison, explicit
USB ADB reverse and synthetic scoped memory task. No account credentials or
owner token should ever be transferred to Android, no public port, no broad
access. Remove reverse after test and revoke synthetic device grant.
