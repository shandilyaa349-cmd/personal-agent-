# LIVE_TEST_REPORT — exact five gates (30 December 2026)

All actual tests were run on the owner's physical Windows computer with isolated source and disposable synthetic app data. The running v0.3.1 installation, live conversations, external account credentials and remote refs were not changed. "PASS" is limited to the stated actual controlled scope; fixture tests are not proof of a real external account or broad device control.

| Gate required by submitted prompt | Status | Evidence |
|---|---|---|
| LIVE-01 Local chat, streaming/cancellation and restart | **PASS** | Actual existing local Qwen llama.cpp authorized loopback endpoint, separate candidate service processes. On final integrated code 15 streamed deltas, first 0.27s and last 0.59s (warm CPU; prior independent run 4.63s/5.98s). Cancel accepted after first delta, **0 further deltas after acknowledgement**; cancelled partial assistant response not persisted. Actual process terminate/restart in same disposable app root, complete chat preserved, cancelled user turn retained, no executed tool tasks. `qa-evidence/live_v06_chat_restart.py`. |
| LIVE-02 Browser render/extract, forbidden redirect, takeover and STOP | **PASS — owned fixture scope** | Actual Windows Chrome / Playwright on candidate: actual screenshot PNG and DOM text changed after controlled fill, forbidden redirect blocked by deny-only proxy and exact request failure; recovery creates a new owned fixture tab; owner lease denies automated actions and wrong tokens, owner fixture click/reset verified, explicit return invalidates old token, STOP invalidates active session/lease even after resume. Integrated dashboard actual Chromium rendered viewport, released/closed session. Separate actual IANA HTTPS reader approved GET 200, title IANA-managed Reserved Domains. No arbitrary external site control. `local_agent/tests/test_browser_session.py`, `web/tests/master_workbench_smoke.py`. |
| LIVE-03 Paired Windows device, approved app, type/stop/screenshot | **PARTIAL — actual owned editor PASS** | Real physical Windows session 1, candidate-owned process PID 10532 active visible edit HWND, one approved sample text write via native targeted SetWindowTextW and exact GetWindowTextW readback. Receipt `79b53fd31862467e97b9f9f4ba37824a`, SHA-256 `05dccc4a8a17afe7dcbf25093efbcb53a9aa649002e10bab3375e98a0816c55e`, input count 1. Missing auth/mismatched token or text/replay denied, owned window closed; STOP closed second preview, no stale edit after resume. Direct-loopback signed pairing independently verified but no paired desktop-input grant or actual remote device transport; no native screen capture, human native takeover click or external app typing. Thus full LIVE-03 gate not proven. `desktop/windows_editor_acceptance.py --confirm-owned-synthetic`. |
| LIVE-04 Durable work, process restart/single run/cancel future | **PASS** | Actual three official candidate process starts, scheduled harmless recurring checklist with 6s delay, stopped before first due, restarted and occurrence completed once. Job `50d7372cf8794c359930919e9f651480`, run `6e3186c3167a4edea2fda7c9a78f1faa`; exact checklist persisted unchecked as intended. Canceled next occurrence, restarted and waited 59.5s until after cancelled due time, exactly one completed row, no second occurrence. `qa-evidence/live_v06_durable_restart.py`. |
| LIVE-05 Authorized connector + data/export/delete | **PARTIAL — real public connector and disposable recovery PASS** | Actual owner-approved public GitHub GET matching `shandilyaa349-cmd/personal-agent-`, default branch main, no external credential sent; one-time replay denied. Actual IANA public GET returned title IANA-managed Reserved Domains. Actual Windows DPAPI local *synthetic* grant provision and revoke, prior preview/read denied before any provider request; scope/malformed access, missing write endpoint, no secret in metadata. Exported only synthetic registered text (one file), verified old token/fixture secret absent; exact confirmed disposable reset, replay denied, fresh STOP, old token HTTP401 and new token HTTP200, no surviving tasks/grants. No valid user-authorized external test account credential was provisioned, so authenticated external connector gate remains blocked. `qa-evidence/live_v06_public_scope.py`, `local_agent/tests/test_maintenance.py`. |

**Result:** 3 scoped full gates passed; 2 partially completed with actual tested components and clearly identified unimplemented/blocked requirements. All 5 were executed/attempted with actual local processes or real public source checks. No simulated provider result counted as an authenticated external account. Real phone acceptance is additional and blocked: ADB authorized device list empty; current Android candidate compilation locally blocked because JDK/SDK components absent. Prior v0.4 hosted Android job passed only for that prior commit.

## Integrated regression
- Windows combined backend + desktop: **198 executed/discovered, 189 passed, 9 skipped, 0 failures, 0 errors** (43.848 s initial integrated run, actual Chrome available). Skip details are in qa-evidence/v06-combined-regression.txt.
- Web production static build and TypeScript passed, 7 parser/PWA tests passed (0 skipped/fail).
- Four actual Windows Chromium dashboard workflows passed: master workbench (resource/custom MCP + skill review/specialist + controlled browser), memory provenance edit/disable/re-enable/delete and responsive widths, streaming/cancel/session switch/STOP/PWA cache, vault/device controls (synthetic credential transport clearly labeled).
- Actual fixed local MCP stdio child handshake/tools/list/call, exact schema, pre-init invalid request/replay denied, minimal child environment, STOP epoch invalidation and cancellation/reaping. Synthetic bundled fixture tool domain, not remote integration.
- Actual local OS resource API snapshot, aggregate bound/no secret metadata, actual GUI confirmation of local sample.
- Earlier separate specialist regression showed an intermittent Windows socket WinError 10053 in unchanged browser fixture; isolated fixture passed, final full integration with explicit local NO_PROXY and actual Chrome passed. Browser session separate transient Chromium error page after attempted redirect fixed by recreating the owned fixture tab; subsequent 21/21 focused tests passed and integrated UI gate passed.
- Existing public main and dev/v0.4 green checks verified independently; local v0.6 not pushed or hosted-tested.

## Reproduce
Run from candidate root with explicit installed Python dependencies and configured local model only for LIVE-01. Use disposable paths.
```text
python -m unittest discover -s local_agent/tests -v
python -m unittest discover -s desktop/tests -v
cd web && npm ci && npm run typecheck && npm run build && node --test tests/chat-stream.test.mjs tests/pwa.test.mjs
python web/tests/master_workbench_smoke.py
python web/tests/memory_browser_smoke.py
python web/tests/stream_browser_smoke.py
python web/tests/secure_controls_smoke.py
python qa-evidence/live_v06_chat_restart.py
python desktop/windows_editor_acceptance.py --confirm-owned-synthetic
python qa-evidence/live_v06_durable_restart.py
python qa-evidence/live_v06_public_scope.py
```
Chromium-backed workflows require `python -m pip install -r local_agent/requirements-browser.txt`, actual Chromium/Playwright, CHROMIUM_PATH/PERSONAL_AGENT_CHROMIUM_PATH and local NO_PROXY. Web commands run from web; remaining Python commands run from repo root. The native Windows acceptance explicitly opens an app-owned synthetic window only. Never run reset against production or invoke any private account without separate explicit vault provisioning and consent.

## v0.7 integrated release checks
Real Windows combined regression 227 run, 218 pass, 9 platform skip, no failures/errors. New Chromium workbench passed: registered revisions including restore, project linked memory and versioned approved workflow, local QR => actual pinned TLS P-256 synthetic-device session read and revoke, and owned Windows screenshot/click/type/scroll/exclusive takeover/return. See test source web/tests/release_workbench_smoke.py. No external authenticated account or actual Android. Original five v0.6 gates retain their exact evidence: LIVE-01, controlled LIVE-02, LIVE-04 pass; LIVE-03 and LIVE-05 remain partial (not end-to-end remote phone or external authenticated account). Do not label separate tested steps as full phone/agent chains.

## Hosted verification and separate native package
[Full hosted CI](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52781637754) on d095bb0a5e864d2e8fcd34affba86e1a35a460bf succeeded in all five jobs including new browser workbench and Android unit/lint/build. Native packaged Windows acceptance PASS (fresh synthetic root, bundled runtime, local dashboard/auth, actual approved DOCX verified, STOP/resume). Debug APK independently matched actual hosted checksum/signature report, but no Android hardware acceptance; no full cross-device chain or authenticated account test.

## v0.8
v0.8 actual independent Windows HTTP autonomous dependent chain restart (exact note once), actual dedicated application process/navigation/export/STOP, real TLS delta sync, actual Chrome owned tabs/exact form/download and approved IANA public HTTPS, actual new generated Office file bytes independently reopened. These are bounded slices; complete cross-device physical, authenticated external account and unconstrained autonomous chain remain partial. Integrated candidate E2E and hosted CI pending in this record.

## Actual isolated local model evidence
Actual isolated Qwen 2.5 0.5B Q4_K_M llama.cpp model proposal on loopback 18082 produced two typed dependent steps; no action before approved exact plan, both verified completed once. Measured startup 3.078s, plan 3.344s, reviewed execution 0.797s. Note 43 bytes digest verified; checklist returned Read/Review rather than requested Review/Water: structural execution PASS, semantic adherence partial, not general intelligence. Separate process stopped; existing stable 8081 remained listening. See qa-evidence/v08-model-acceptance.json.

## Corrective acceptance evidence
Actual 7 dashboard workflows passed on Windows across integrated retests, plus dedicated app UI. Actual local-model reviewed plan/execute loop passed structural scope, synthetic client TLS batch passed, Office documents reopened separately. Physical Android/user-authenticated external account and full open-ended autonomous tool chain still unverified.
