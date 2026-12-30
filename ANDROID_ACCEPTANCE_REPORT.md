# Android candidate acceptance
- Debug application ID com.aman.personalagent.candidate, version 0.7.0-candidate, separate from stable. Candidate Gradle unit/lint/assembleDebug/assembleDebugAndroidTest and signature/digest checks are in hosted CI; pending at this record.
- Real Android Keystore P-256 signing is implemented with non-exportable key; pinned private TLS, restricted localhost only, QR import via user-selected image, manual JSON alternative. Android unit and instrumentation sources are included; **not evidence of actual physical execution**.
- ADB device list empty, local Java/Android SDK unavailable. Physical install, microphone permission denial, STT, TTS, cancel, call screening and ACTION_DIAL, restart, QR/USB acceptance blocked. User must connect an authorized USB-debug device. No call recording/audio capture.
- Actual v0.6 hosted baseline APK SHA256 33c84a900b55bb3af76d30472442edd9080306cc740fb553e73487f35e0ccb09, not v0.7 proof.
