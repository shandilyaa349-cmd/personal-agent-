# Genuine hosted phone UI background-chat acceptance

This opt-in fixture uses the existing disposable API36 CI emulator, exact candidate APK/test signatures, AndroidKeyStore non-exportable P-256, explicit owner offer and local USB adb reverse TLS. No real phone, real credentials, external account or external communication.

1. Prepare the candidate's fresh production identity; owner creates a real scoped chat session and explicit exact three-scope offer.
2. Enroll the exact key through actual production PhonePairingClient, launch real MainActivity, open Setup, type a fixed synthetic prompt into the real background chat UI, click Send background message and require queued acceptance visible. Host worker must be running with matching device, message and content digest.
3. Close the real Activity. Force-stop only the verified disposable candidate and require process absent. Assert worker still running before releasing a gated synthetic local model adapter. Confirm worker reaches completed while candidate remains absent and exact persisted user/assistant messages on host. No actual LLM output is claimed.
4. Start fresh Android instrumentation and Activity, reload exact saved grant, click Refresh chat and progress in real UI and require visible completed turn plus exact response. Prove same device ID. Only then report PASS.

Separate explicit backgroundChatFixtureOnly runner flag, guarded emulator/candidate. Ordinary instrumentation intentionally skips those three methods; CI runs them separately after the encrypted-memory fixture. No fake completion or passing on missing markers. Test evidence JSON distinguishes actual signed UI/lifecycle transport from synthetic inference; no actual physical phone or general model acceptance.

Host parser tests are local only. New Android UI and CI acceptance need actual hosted run. Local authorized adb devices list remained empty and Java absent. No emulator started on user's laptop.
