# Personal Agent OS v0.5 secure development — acceptance report
Date: 30 December 2026 (IST)
Base: development/v0.4-core 60cb19bebe328cb718f3ae3d32defb5158db106c
Candidate: development/v0.5-secure (local checkout; not merged, pushed, or installed)
Decision: GO for controlled Windows local development preview; NO-GO for external/remote or Android production release.

## Verified evidence

| Capability | Evidence and status |
|---|---|
| Streaming local model | **LIVE PASS**: actual Windows Qwen llama.cpp on the existing authorized 127.0.0.1 model service, isolated candidate Uvicorn API and disposable data. 13 incremental deltas, first 1.72 s, last 2.06 s. Final assistant response persisted; session isolated. Second actual model request cancelled after the first delta; assistant partial not saved, one user turn remained, zero agent tasks. Existing model/service/data unchanged. |
| Browser/stream UI | **PASS**: actual Windows Chromium + local FastAPI, deterministic synthetic model adapter (not a second Qwen inference test). Progressive rendering, terminal history, cancellation, switching sessions without bleed, global STOP/resume. |
| PWA | **PASS, local shell only**: actual Chromium standalone manifest and service-worker cache inspection; only anonymous offline.html stored; localStorage and sessionStorage empty. All API responses no-store; no credentials or conversation cache. No remote PWA transport. |
| Credential storage | **PASS, Windows**: distinct DPAPI CurrentUser protected vault. Actual encrypt/decrypt, tamper rejection, reopen and local revocation, atomic ciphertext file. Interactive CLI uses hidden input and explicit approval. Unsupported OS vault fails closed. Synthetic provider only in tests. Does not retrieve GCM or Dot account tokens. |
| Real connector | **LIVE PASS, public read only**: exact approved GET to https://api.github.com/repos/shandilyaa349-cmd/personal-agent- returned the matching public repository and default branch main; no Authorization header/credential sent to GitHub. Approval preview did not perform network; one-time replay denied. Authenticated metadata adapter tested using synthetic transport and scoped vault grants only; no live authenticated account. No GitHub writes, issues, emails, or general REST access. |
| Vault and device UI | **PASS**: real Chromium + local API; explicit preview/approve, mock authorized GitHub metadata, public-no-credential mode, no exposed credential, revoke, incorrect fingerprint denied, local signed pairing grant, revocation. External mock results are not actual authenticated account evidence. |
| Scoped browser navigation | **LIVE PASS for one public destination**: exact approved HTTPS GET of https://www.iana.org/domains/reserved returned HTTP 200, title IANA-managed Reserved Domains. Example.com was attempted and failed with 502 in a separate check. Private/link-local/IP literal/redirect/download/subresource/STOP restrictions tested. Output inert text only; no scripts, iframe, nested network, cookies or interactive external browser. |
| Controlled browser lab | **PASS**: 8 tests using actual Chromium including synthetic site render/fill and authorized receipt, invalid/replayed token and STOP rejection. Not an external website submission. |
| Device pairing | **PASS, direct loopback TCP only**: Ed25519 key proof; single-use bound challenges, expiry, scope checks, replay/concurrency rejection, owner revoke, STOP, direct-loopback/forwarded/cross-origin deny, restart persistence of grants. Status-only owner UI; API supports a separately explicit single-session read. No owner bearer distribution, phone relay, public listener or LAN exposure. Actual Android/PWA remote transport remains blocked. |
| Android speech/calls | **SOURCE HARDENED, BUILD/DEVICE BLOCKED**: foreground focus/STOP gates, 15s speech timeout, stale callback rejection, on-device STT/TTS only, validated ACTION_DIAL and opt-in CallScreening role. Static source/manifest checks pass. Added two JVM unit tests and two instrumentation tests, **not executed**. Local Gradle command failed due missing Java/JAVA_HOME and SDK platforms/build-tools. Actual adb devices -l empty; no physical phone or emulator authorized. No real call, recording, notification access or permission changes. |
| Combined regression | **PASS**: Windows backend + desktop 156 discovered, 147 passed, 9 platform/optional skips, 0 failures/errors. Production web build/typecheck and 7 TS parser/PWA unit tests passed. Separate 8 browser-lab tests all passed with real Chromium plus two browser E2E flows. Counts overlap suites and are not a sum of distinct tests. |
| Hosted CI | Prior main 1ff48031a34024454b2953ccfbcfe1a48bcc6f6b [4/4](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52764376894) and development/v0.4-core 60cb19b [5/5](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52764383505) succeeded. This candidate has not been pushed or run on hosted CI. Updated workflow compiles Android instrumentation and runs Chromium E2E from built web artifact when subsequently authorized. Do not call candidate hosted-green. |

## Safety boundary

- Loopback server 127.0.0.1 only; no firewall, LAN, public API, relay, or VPN changes. Never expose the owner token or dev server.
- No general terminal, unrestricted file access, autonomous tool execution, secret printing, external outreach, arbitrary browser control, hidden call recording, root, or paid API.
- Existing app-owned workspace and synthetic browser lab preserved. The model is a draft generator; output has no tool authority.
- External reads require user preview and exact one-time approval. Revocation prevents future use; cannot recall a network request already dispatched.
- Credential-backed GitHub read consumes separately approved exact repository grant; fixed host/GET route only, TLS and redirect/proxy disabled, bounded output. No raw credential HTTP input or API output.
- Local Windows vault uses DPAPI security of current Windows account; cannot protect a compromised OS/account or a running malicious process under that identity. Revoking a local grant removes it from this app; revoke the provider token separately with GitHub when desired.
- Device scope is read-only and exact; pairing protocol is not equivalent to secure remote connectivity. Actual Android app remains offline/no phone-data sync. No permission bypass or protected SIM/WhatsApp audio.

## Reproduce local QA

In an isolated checkout, Python with requirements installed:
- `python -m unittest discover -s local_agent/tests -v`
- `python -m unittest discover -s desktop/tests -v`
- `cd web && npm ci && npm run typecheck && npm run build && node --test tests/chat-stream.test.mjs tests/pwa.test.mjs`
- Install optional Playwright browser test dependency and Chromium; set CHROMIUM_PATH to actual browser executable. From repo root run `python web/tests/stream_browser_smoke.py` and `python web/tests/secure_controls_smoke.py`. These fixtures do not hit any external provider or real account.
- Android after JDK17 and SDK36/build-tools 36.0.0 configured: `gradlew testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest`. Physical acceptance requires owner-authorized USB debugging, test on phone, and separate consent for mic, notification, and Call Screening role. See Android DEVICE_TEST_PLAN.md. No actual call placed.

## Remaining release gates
1. Authorized actual Android phone, successful candidate APK build, run instrumentation and real user-controlled STT/TTS and supported call screening/dialer checks. Actual call audio capture is not supported, not a release goal.
2. Private transport design/security review and real device pairing with secure non-exportable device key. Never publish localhost API; owner token stays on laptop. Full cross-device continuity and takeover not verified.
3. User locally provisions a least-privilege GitHub fine-grained repository metadata:read token only if they want the authenticated path tested. Public connector already verified without any token. No private-account or other connector claims.
4. Hosted new-branch QA, package source verification, separate native Windows install acceptance, backup and owner approval before replacing known live v0.3.1. Main and existing dev remain green and untouched.
5. Full 86-capability spec still partial; standalone streaming, document generation, local pairing and public read are evidence for slices, not proof of all exact LIVE-01/03/05 chains.
