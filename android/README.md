# Personal Agent

Native Kotlin + Jetpack Compose personal Android communication assistant, independent of AGROVERSE and ANSU. Local-first, no paid APIs, no accounts required. The default app declares no Internet permission, root access, Accessibility service, call log permission, or unofficial WhatsApp access. Target Android API 36; minimum Android 10 (API 29). Voice recognition requires Android 12+ and an installed on-device speech model.

## Install and run

Open this project in Android Studio. Set up JDK 17 or compatible, Android SDK Platform 36 and Build Tools 36.0.0. The bundled Gradle wrapper pins 8.11.1. On Windows use gradlew.bat instead of ./gradlew:
```bash
./gradlew testDebugUnitTest lintDebug assembleDebug
```
If you have the debug APK, copy it onto your Android phone, allow installation from the file manager you use, and open it. Re-disable the install permission after installing. This is a debug build, not a Play Store production release. Do not install a debug build on a device that contains sensitive production data until you have reviewed the code.

In Setup:
1. Review notification access, open Android notification listener settings, and grant access only if you consent. Return to the app and enable monitoring.
2. Receive a fresh notification from a trusted personal WhatsApp chat. The app only permits identifiable direct conversations; initially it exposes the display name, not retained text. Allow that conversation and wait for a new notification. Group summaries, missing stable identifiers, sensitive content and stale messages are ignored.
3. Select Hindi, English or Hinglish, review the generated draft, edit it, then explicitly approve. Only a still-active, exact supported reply RemoteInput action can dispatch. A dispatched action is not delivery confirmation. If unavailable, reply in WhatsApp yourself.
4. Opt into encrypted local memory only if wanted. The app keeps up to 30 days of retained messages, with AES-GCM content encryption and an Android Keystore key. The database contains non-content metadata (timestamps, opaque conversation IDs, priority flags); full-disk encryption and secure deletion are not claimed. Erase memory in Setup; this does not delete original chats.
5. Optionally request Android's call-screening role, then enable observation. All incoming calls are allowed. A failed network verification is only a possible spoofing signal, not proof of spam. Explicit missed-call notifications may be recognized; full call history, SIM audio and automatic answering are not available.
6. Grant microphone only for an explicitly started voice command. No background listening or cloud fallback. Install the phone's offline speech/TTS language data separately if unavailable. Supported commands: stop, summary, open inbox. TTS test speaks a generic phrase, not incoming private content.
7. Enable daily review and choose local follow-up reminders. WorkManager is best effort; device battery management may defer delivery. No external calendar events or commitments are made.
8. STOP immediately disables monitoring, reply dispatch, call observation, local memory capture and scheduled notification work. Existing stored memory is not erased unless you choose Erase; revoke Android notification and call-screening permissions separately if desired.

## Capability status

| Feature | Implementation |
|---|---|
| Android dashboard, permission screens | Native Compose source |
| WhatsApp permitted notification listener | Supported MessagingStyle direct conversations only; strict identity/age checks |
| Approval-gated direct replies | Android RemoteInput where the notification has a unique exact supported reply action, otherwise unavailable |
| Hindi/English/Hinglish draft, prioritization, follow-up | Offline deterministic rules, not a trained LLM; manual approval for every reply |
| Incoming/call-screening | Android CallScreeningService, allow-only; carrier verification advisory |
| Missed calls | Recognizes explicit permitted category only; does not infer missed from generic text |
| Local database | Room encrypted message bodies and reminders, Android Keystore AES-GCM |
| Voice | Android on-device SpeechRecognizer and offline Android TTS; installed voice/models required |
| Summary and reminders | WorkManager, local data only; notification permission needed |
| Emergency stop | Disables app operations without changing Android global permissions |
| llama.cpp / Sherpa-ONNX | Not included in this build; no bundled model or JNI runtime |
| Optional Ollama | Not included; no Internet permission in default variant |
| WebRTC | Not included; no signaling or separate voice-call session available |
| InCallService | Not enabled; this is not a safe full default dialer replacement |
| Official WhatsApp Business Calling | Not included; eligibility and free operation not established |
| Personal WhatsApp/SIM call audio | Unsupported; no hidden recording or permission bypass |

## QA boundaries

Unit tests use fictional strings/policy conditions, not simulated claims of successful external integrations. Real device tests must validate notification identity, response action, Android role grants, call screening duration, unlock and revocation, Room encrypted storage, re-launch persistence, on-device speech and notification delivery. Run device instrumentation with `./gradlew connectedDebugAndroidTest` on a test phone/emulator. No personal WhatsApp messages or real calls were used in development. See TEST_REPORT.md for exact actual build/test results.

References: Android [NotificationListenerService](https://developer.android.com/reference/android/service/notification/NotificationListenerService), [RemoteInput](https://developer.android.com/reference/android/app/RemoteInput), [CallScreeningService](https://developer.android.com/reference/android/telecom/CallScreeningService), [InCallService](https://developer.android.com/reference/android/telecom/InCallService), [Android Keystore](https://developer.android.com/privacy-and-security/keystore), [WorkManager](https://developer.android.com/topic/libraries/architecture/workmanager).

## v0.2 approved actions
This release adds a deterministic command surface to hand Android Settings, calculator, safe-shaped HTTP(S) links, and phone-number dialer actions to Android, after exact approval. In-app typed and offline voice-recognized commands use the same explicit review. User-chosen document-picker export writes actual UTF-8 text, and a 2–8-step checklist is persisted as individual encrypted local tasks. See [Agent quickstart](AGENT_QUICKSTART.md) for examples. An external app's action/result is not verified. No automatic calls, arbitrary UI clicks, credential collection, external message automation, or full-control claims.

## v0.3 native workspace enhancements
Original focus home includes actual local counts, task progress, editable command shortcuts, and record filters. Adds approved calendar event draft, calendar launcher, timer and map-query handoffs using supported Android intents. The SET_ALARM normal permission enables Android Clock's timer intent. No new dangerous permission, no INTERNET, no accessibility automation and no automatic calls/messages. External apps may use their own network or storage and the assistant cannot validate their ultimate action completion.
