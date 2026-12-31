# Genuine hosted phone UI background-chat acceptance

This opt-in fixture uses the existing disposable API36 CI emulator, exact candidate APK/test signatures, AndroidKeyStore non-exportable P-256, explicit owner offer and local USB adb reverse TLS. No real phone, real credentials, external account or external communication.

1. Prepare the candidate's fresh production identity; owner creates a real scoped chat session and explicit exact three-scope offer.
2. Enroll the exact key through actual production PhonePairingClient, launch real MainActivity, open Setup, type a fixed synthetic prompt into the real background chat UI, click Send background message and require queued acceptance visible. Host worker must be running with matching device, message and content digest.
3. Close the real Activity. Force-stop only the verified disposable candidate and require process absent. Assert worker still running before releasing a gated synthetic local model adapter. Confirm worker reaches completed while candidate remains absent and exact persisted user/assistant messages on host. No actual LLM output is claimed.
4. Start fresh Android instrumentation and Activity, reload exact saved grant, click Refresh chat and progress in real UI and require visible completed turn plus exact response. Prove same device ID. Only then report PASS.

Separate explicit backgroundChatFixtureOnly runner flag, guarded emulator/candidate. Ordinary instrumentation intentionally skips those three methods; CI runs them separately after the encrypted-memory fixture. No fake completion or passing on missing markers. Test evidence JSON distinguishes actual signed UI/lifecycle transport from synthetic inference; no actual physical phone or general model acceptance.

Host parser tests are local only. New Android UI and CI acceptance need actual hosted run. Local authorized adb devices list remained empty and Java absent. No emulator started on user's laptop.


Exact hosted run 52946934448 (156ec4a): Android ordinary instrumentation reported 20 tests, zero failures/errors and five separately gated fixture skips. The actual signed remote-memory fixture passed. Background chat separately failed submitThroughUi (codes [1,-2], final [-1]); raw assertion was deliberately not logged, so the exact failed stage is unknown. Source inspection found the old test could scroll past input and use a different visible EditText, while its one-way swipes could not recover a clipped earlier node. This candidate uses stable semantic tags on real controls, scrolls each exact target into view, checks enabled state and exact synthetic text, performs actual Compose actions, and clears focus on send. Host gates, one-submission check, queued receipt, process absence, persisted completion and reopened UI checks remain required. Failure messages now report only a method-specific allowlisted stage label, never arbitrary device content. Hosted rerun required.

Focused local Python fixture protocol/parser and real pinned TLS host-port regressions: 7 tests passed on Windows, including allowlisted target-record failure stages, no leakage of fixture payloads, and unchanged strict lifecycle acceptance. No Java/Android build toolchain or authorized Android device is available locally; Android compile and actual hosted UI rerun remain pending.
