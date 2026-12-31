# QA evidence — v0.4 development batch

[Current v0.4 Phase 0–1 report](docs/PHASE_01_REPORT.md) and [86-capability status](FEATURE_STATUS.md). Current local suite 96 backend + 24 desktop checks; actual Chromium and model/session/restart acceptance. Hosted branch check pending. Earlier v0.3.1 release evidence below is historical, not a v0.4 Windows or Android device sign-off.

---

# Personal Agent OS v0.3.1 QA — 30 Dec 2026

**Verdict: local functional beta; not yet full Muse/Dot capability or production certification.** Built from unchanged v0.2 source. Personal Agent v0.2 was deployed on the owner's actual Windows laptop, downloaded model/runtime hashes verified, an embedded launcher import error corrected, real model planning proof `source=llama.cpp`, `executed=false`, dashboard HTTP 200. v0.3 introduces new functionality and must be accepted independently on devices.

## Test results

| Lane | Test result / evidence |
|---|---|
| Backend | **79/79 passed**, root independently reran. Real Uvicorn HTTP E2E: 3-step goal awaits approval, no file before approval, then exact nested workspace create/readback and note completed. Actual local EML import/read approved through HTTP; untrusted label. Recurring bounded local goal due-time test uses shifted clock in temp database, not an elapsed 24h schedule. Tests include cancellation, STOP, replay/interrupt recovery and schema migration. |
| Mail | 9 targeted module tests included in backend 79: actual synthetic EML files, headers, plain text, secret-like lines redacted, HTML and attachments not opened, symlink/hardlink, traversal and oversized rejection, max 60 listed messages. No live mailbox account or external sending. |
| Research | 20 targeted tests included in backend 79; 2–4 explicit HTTPS sources, fixed evidence citations and per-source status. Real socket-backed HTTP fixture extraction and redirect blocking; actual public requests Example.com/IANA failed DNS resolution in build environment. No fabricated citation or successful live research claim. |
| Web | Next.js build + TypeScript typecheck passed; fresh Chromium E2E using actual local backend and final responsive UI: v0.2 flows, approved goals/cancellation, workspace creation/readback and downloads, STOP, local activity, mobile/desktop no overflow. Screenshots captured from real test app (clean synthetic workspace); no live model/external account tested by browser. |
| Desktop | **24/24 passed**, root independently reran: fixed embedded Python launcher import, six exact approved app dispatchers (mocked Windows transport), symlinks/reparse checks and platform rejection. Archive CRC, exact source/static bytes and PE runtime inspection, extracted backend/dashboard real Linux startup/health HTTP 200, isolated module import verification. Actual v0.3 native Windows isolated acceptance later passed on the owner laptop; v0.3.1 hotfix native retest pending (native model/desktop launch not claimed). |
| Android | **26/26 Gradle unit tests passed**, signed debug APK assembled, archive and v2 signature verified. Same v0.2 signing certificate, version 3 / 0.3.0, com.aman.personalagent, min SDK29 / target 36. Includes supported approved calendar, maps, timer and app actions. Actual device not attached. Full Gradle run 56 tasks in 6m08s, lint 0 errors / 19 warnings. |
| CI | Workflow YAML parsed locally. Core tests on push/PR/manual and daily scheduled core-only; Windows, web, Android jobs on non-scheduled events. No hosted run until repository/account authorization succeeds. |

**129 automated unit/integration checks (79 + 24 + 26) passed**, plus separate actual backend/browser integration and package smoke. Some Windows code-path tests use mocks; no claim of 129 independently live external integrations.

## Artifact integrity

- Windows x64 portable: `Personal_Agent_OS_Windows_x64_v0.3.1_Portable.zip`, 19,198,677 bytes, SHA256 `f2173e9aa36a937cf5aa6379df7b7bd9d701e6d8c319684821313f5626da0ee1`.
- Android: `Personal_Agent_OS_Android_v0.3.apk`, 28,103,255 bytes, SHA256 `f6882b57d73775b488804c692adec6b0170166dafd3d512da7e208f48658044a`.
- Source includes complete code, CI, documentation, test fixtures, and built desktop web assets, excluding credentials, private data, build caches, model weights and APK signing keys.

## Security and feature states

- All implemented tools use local/explicit targets; approve exact ordered steps before outside effects. Recurring goal restricted to local reads and generation, capped 31 total runs, no automatic external actions. STOP pauses work; cannot undo completed side effects. Workspace files hash-verified, no overwrite, path escape or arbitrary filesystem read. Mail interpreted as untrusted, no attachment/HTML/network execution.
- Public website research live cloud DNS blocked; static HTTP extraction is narrower than real browser operation. Live email connector, real send, general mouse/keyboard and signed-in browser, remote sync, native Android local LLM and live voice calls not implemented or verified.
- The optional Windows model requires local CPU/RAM and one verified ~520 MB download, reused if present. No paid API or mandatory cloud. Local service must be running for schedules. No external messages, no payments, no real private data used in QA.
- GitHub private repository creation and push await secure owner sign-in/actual write authorization. No repo or source publication is claimed.

## Native acceptance next

Run `runtime\python.exe -m desktop.windows_acceptance --confirm-synthetic` from extracted portable folder on a confirmed Windows x64 test device; use explicit optional action labels only if an interactive owner wants that test. Test actual approved file/goal workflow with isolated synthetic data before upgrading an existing install. Test Android install, startup, app intent handoffs, opt-in notifications, call/voice compatibility and STOP on real device. Never confuse simulated transport tests with live device execution.

## v0.3.1 emergency STOP hotfix

Independent reviewer reproduced a second research source starting after STOP while first source was in flight. Fixed both single and multiple research paths: cancellation callback checked before DNS, after DNS/before TCP, before HTTP transmission, and before the next source; unattempted sources receive explicit stop status. An already-dispatched request cannot be recalled. Threaded actual HTTP regression demonstrated STOP was accepted while first fixture awaited release; second request not dispatched. Three lower-level phase tests passed. The initial v0.3 Windows artifact is superseded; Android APK is unchanged because this bug was in the desktop backend. Repo source hotfix supersedes the original source/bundle.

Authenticated **actual v0.3.1 Qwen CPU plan** via localhost returned HTTP 200, source llama.cpp, exact requested note preview in 4.68 seconds, executed=false; tasks/memory/goal/workspace unchanged. No protected external data, no external sending. One success is not a complex-agent benchmark.

## Native Windows acceptance (initial v0.3 before backend STOP hotfix)

Exact first v0.3 portable SHA verified on the owner laptop in a separate QA folder. Native embedded Python optional AI module import, actual alternate-port API/dashboard HTTP 200, approval-gated workspace create/read and exact canary bytes, note and authenticated DOCX download/OOXML readback passed. Notepad proposal cancelled before opening anything. Isolated test service stopped, running v0.2 untouched. No public research, actual Windows UI launch, real email or real data used. Final v0.3.1 package passed CRC/source parity and extracted Linux startup; native hotfix recheck remains separate.

## Superseding v0.5 secure local acceptance

156 Windows backend/desktop tests, 147 passed, 9 skipped, zero fail; 7 web parser/PWA tests and build/typecheck passed; 8 real Chromium browser lab tests and two local E2E flows passed. Actual Qwen streaming/cancel, IANA exact public reader and GitHub public connector passed. Android compile/physical acceptance and authenticated connector remain unverified; no candidate hosted CI or deployment. See docs/SECURE_V05_ACCEPTANCE.md.

## Superseding v0.6 local master acceptance

198 Windows backend/desktop tests, 189 passed, 9 skipped, zero failure/error; 7 parser/PWA tests, production build/typecheck and four actual Chromium UI workflows passed. Actual local Qwen cancel/restart and durable job single execution/restart/cancel gates passed; owned browser fixture gate passed. Physical owned Windows editor and actual public connector/disposable recovery verified but full paired-device and authenticated external gates partial. Candidate Android physical/build and hosted v0.6 CI not proven. See LIVE_TEST_REPORT.md.


## Expanded v1.2 native and autonomous acceptance

Integrated intermediate source dbc8848: 417 backend tests discovered, 404 passed, 13 skips, zero failures (433.897s); 35 desktop, 31 passed, 4 skips. After final workstreams merged 68 focused tests ran with 67 initial passes and one Retry-After fixture-window mismatch (59 vs 60). Anchored frozen monotonic clock to exact window start, all 4 security retests passed. No reduction in protection. Desktop official Qwen pin regression 6 passed, 1 skip. Final static production build and TypeScript passed. Final hosted CI separately verifies exact source.
