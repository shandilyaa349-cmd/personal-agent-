# Historical v0.1 and v0.2 evidence — Historical baseline v0.1 — Android QA evidence (30 Dec 2026)
- Independent project, package com.aman.personalagent, min SDK29, target SDK36.
- Direct real Kotlin/JUnit run: 20 tests passed, including 7 new local command parsing/sensitivity regression tests and 13 reused communication/call/voice policy tests.
- Offline Gradle attempt reached actual Kotlin compilation. Mid-build security-review source update added a DAO method, leaving stale generated Java; first build failed. Rebuild compiled Kotlin and Java, regenerated Room DAO and schema, and completed assembleDebug. Debug APK 28,037,687 bytes, SHA256 3910e006595ba560cf26e66b6a00aa6b702ccaed560ed535bfa5ff4452c66594. ZIP archive integrity passed, APK signature v2 verified by apksigner, launchable Activity and minSdk29/targetSdk36 confirmed using aapt. Gradle testDebugUnitTest also passed 20/20 (five XML test suites, 0 errors/failures/skips). Android lint completed successfully: 0 errors, 17 warnings; full Gradle rebuild SUCCESS (56 tasks, 3m31s).
- No connected phone/emulator verified. WhatsApp RemoteInput, call screening, live voice/permissions, encrypted Room persistence and WorkManager actual delivery require real-device tests.
- No Internet permission declared. No native LLM, desktop sync, third-party action execution, WebRTC, paid APIs or unauthorized communications linked.

## v0.2 independent build and test evidence
- Gradle offline `testDebugUnitTest assembleDebug lintDebug` executed with JDK 17, SDK 36 and Gradle 8.11.1. Kotlin and generated Java compiled; `testDebugUnitTest` passed all 24 tests (six suites, 0 failed/error/skipped; 4 new device-action router tests). Plain Kotlin CLI/JUnit regression: 11/11 command/router tests passed independently.
- Debug APK 28,070,455 bytes; SHA256 `79efd6e8f6be378629d9d9231d35b33fd96b1b0df08769b6fe938ef3c204fd42`. ZIP integrity and APK Signature Scheme v2 passed. aapt reports `com.aman.personalagent`, v0.2.0 (2), minSdk29, targetSdk36, launchable MainActivity. No INTERNET permission; no CALL_PHONE permission. WorkManager's merged general state/boot/foreground permissions appear in the APK manifest.
- Actual device operations (Settings/calculator/browser/dialer intents, SAF document picker, Room/Keystore/WorkManager on physical device, voice recognition, notification access, WhatsApp RemoteInput and call-screening role) require the owner phone and appropriate user-granted permissions. ADB listed no attached devices; device acceptance tests remain NOT RUN. No external outreach/call was performed; no fabricated evidence.
- See `../qa-evidence/android-v02-build.log`, `../qa-evidence/android-v02-apk-validation.txt` and `../qa-evidence/android-v02-router-jvm.txt` for evidence.
- Full Gradle build: **BUILD SUCCESSFUL in 5m 18s**, 56 actionable tasks executed. Lint: **0 errors, 18 warnings** (8 ApplySharedPref, 9 UseKtx, 1 KaptUsageInsteadOfKsp). No warning claims runtime verification.

## v0.3 actual native build evidence
- Native Kotlin and generated Java compilation passed; `assembleDebug` passed; Gradle unit tests passed all 26 (six suites, 0 failures, 0 errors, 0 skipped). Independent CLI/JUnit command suite passed 13/13.
- Debug APK: 28,103,255 bytes, SHA256 `f6882b57d73775b488804c692adec6b0170166dafd3d512da7e208f48658044a`. ZIP integrity and APK Signature Scheme v2 verified. Manifest package `com.aman.personalagent`, 0.3.0 (3), min SDK29, target SDK36, launchable MainActivity. No INTERNET, CALL_PHONE or location permission. Normal SET_ALARM permission added for clock timer intents.
- New v0.3 router tests cover valid/invalid calendar, timer limits, map queries and sensitive data rejection; they do not launch a phone app. Physical device or emulator remains NOT RUN; ADB listed zero devices. All external Android intents, offline speech, scoped WhatsApp notifications, native text export, local AES-GCM key operations and actual timer delivery remain device acceptance checks. No external message or call executed.
- Evidence in `../qa-evidence/android-v03-build.log`, `android-v03-apk-validation.txt`, `android-v03-test-summary.txt`, and `android-v03-router-jvm.txt`.
- Full Gradle run **BUILD SUCCESSFUL in 6m08s**, all 56 tasks executed. Lint: 0 errors, 19 warnings (8 ApplySharedPref, 10 UseKtx, 1 KaptUsageInsteadOfKsp). See `../qa-evidence/android-v03-lint.txt`.

## v0.4 voice/call hardening and device gate, 30 Dec 2026

- Base source: development/v0.4-core commit 60cb19bebe328cb718f3ae3d32defb5158db106c.
  That base's hosted Android CI passed; changed source must be built/tested again.
- Windows actual adb devices -l: command executed via installed platform-tools, output
  "List of devices attached" with no entries. No physical device or emulator was authorized,
  no install, microphone access, WhatsApp access, phone audio or call performed.
- Actual offline build command gradlew.bat testDebugUnitTest lintDebug assembleDebug --offline
  failed before Gradle: JAVA_HOME unset and no java command in PATH. The visible Android SDK
  had platform-tools/emulator/licenses/system-images, no platforms/build-tools.
- Added foreground-only voice gate, immediate focus/lifecycle/STOP release, two Cancel voice
  buttons, bounded one-shot recognition and TTS (15 seconds), stale provider epoch rejection,
  and strict stopped-state Setup controls. Dialer hand-off now uses validated ACTION_DIAL
  factory, while opt-in call screening still allows every call.
- Added two JVM policy regression cases and two on-device instrumentation tests
  for refused closed speech and dialer Intent (no call). They are NOT RUN at this revision;
  hosted Gradle CI and an authorized physical phone are required.

## v0.7 candidate Android private phone link

See PHONE_PAIRING_ACCEPTANCE.md. Source implemented; physical phone and local Gradle blocked (empty ADB list, Java absent). Hosted test/compile and actual phone acceptance still required. Debug candidate has a distinct application ID; the INTERNET permission is for pinned loopback TLS only in source, and supersedes the older v0.3/v0.4 no-INTERNET statements for this variant.

## v0.8 Android explicit scoped sync and permission gate

See PHONE_SYNC_ACCEPTANCE.md. Candidate source and seven additional JVM plus one Android instrumentation regressions added. Local Gradle blocked (Java absent) and ADB returned no connected devices; existing AVD untouched due low RAM. No physical/emulator acceptance claim.

## v0.9 voice consent, local transcript and Android fixture acceptance

See VOICE_TRANSCRIPT_ACCEPTANCE.md. Added four JVM and four Android instrumentation test cases. The actual local Gradle attempt was blocked by absent Java and no authorized ADB devices; no emulator booted. Hosted compile/test and physical speech/calling/USB acceptance must be reported separately, with fixture-only flag on disposable emulator.

## v0.10 exact phone encrypted-memory submission

See REMOTE_MEMORY_TASK_ACCEPTANCE.md. Actual isolated real TLS server regression passed 15/15 (four new remote-memory tests), owner pairing UI typecheck passed. Android source, two JVM and two emulator-only instrumentation fixture tests added; physical ADB empty, local Java unavailable. Hosted disposable actual Android protocol runner configured, not yet verified at this revision.
