# Personal Agent OS v0.3 QA — 30 Dec 2026

**Verdict: local functional beta; not yet full Muse/Dot capability or production certification.** Built from unchanged v0.2 source. Personal Agent v0.2 was deployed on the owner's actual Windows laptop, downloaded model/runtime hashes verified, an embedded launcher import error corrected, real model planning proof `source=llama.cpp`, `executed=false`, dashboard HTTP 200. v0.3 introduces new functionality and must be accepted independently on devices.

## Test results

| Lane | Test result / evidence |
|---|---|
| Backend | **75/75 passed**, root independently reran. Real Uvicorn HTTP E2E: 3-step goal awaits approval, no file before approval, then exact nested workspace create/readback and note completed. Actual local EML import/read approved through HTTP; untrusted label. Recurring bounded local goal due-time test uses shifted clock in temp database, not an elapsed 24h schedule. Tests include cancellation, STOP, replay/interrupt recovery and schema migration. |
| Mail | 9 targeted module tests included in backend 75: actual synthetic EML files, headers, plain text, secret-like lines redacted, HTML and attachments not opened, symlink/hardlink, traversal and oversized rejection, max 60 listed messages. No live mailbox account or external sending. |
| Research | 17 targeted tests included in backend 75; 2–4 explicit HTTPS sources, fixed evidence citations and per-source status. Real socket-backed HTTP fixture extraction and redirect blocking; actual public requests Example.com/IANA failed DNS resolution in build environment. No fabricated citation or successful live research claim. |
| Web | Next.js build + TypeScript typecheck passed; fresh Chromium E2E using actual local backend and final responsive UI: v0.2 flows, approved goals/cancellation, workspace creation/readback and downloads, STOP, local activity, mobile/desktop no overflow. Screenshots captured from real test app (clean synthetic workspace); no live model/external account tested by browser. |
| Desktop | **24/24 passed**, root independently reran: fixed embedded Python launcher import, six exact approved app dispatchers (mocked Windows transport), symlinks/reparse checks and platform rejection. Archive CRC, exact source/static bytes and PE runtime inspection, extracted backend/dashboard real Linux startup/health HTTP 200, isolated module import verification. No v0.3 physical Windows runtime confirmation at release packaging. |
| Android | **26/26 Gradle unit tests passed**, signed debug APK assembled, archive and v2 signature verified. Same v0.2 signing certificate, version 3 / 0.3.0, com.aman.personalagent, min SDK29 / target 36. Includes supported approved calendar, maps, timer and app actions. Actual device not attached. Full Gradle run 56 tasks in 6m08s, lint 0 errors / 19 warnings. |
| CI | Workflow YAML parsed locally. Core tests on push/PR/manual and daily scheduled core-only; Windows, web, Android jobs on non-scheduled events. No hosted run until repository/account authorization succeeds. |

**125 automated unit/integration checks (75 + 24 + 26) passed**, plus separate actual backend/browser integration and package smoke. Some Windows code-path tests use mocks; no claim of 125 independently live external integrations.

## Artifact integrity

- Windows x64 portable: `Personal_Agent_Windows_x64_v03_portable.zip`, 19,198,309 bytes, SHA256 `2cad6e2d2eb3427e63634d104aeefe75476679d756438db40157a8f5f9e84410`.
- Android: `Personal_Agent_OS_Android_v0.3.apk`, 28,103,255 bytes, SHA256 `f6882b57d73775b488804c692adec6b0170166dafd3d512da7e208f48658044a`.
- Source includes complete code, CI, documentation, test fixtures, and built desktop web assets, excluding credentials, private data, build caches, model weights and APK signing keys.

## Security and feature states

- All implemented tools use local/explicit targets; approve exact ordered steps before outside effects. Recurring goal restricted to local reads and generation, capped 31 total runs, no automatic external actions. STOP pauses work; cannot undo completed side effects. Workspace files hash-verified, no overwrite, path escape or arbitrary filesystem read. Mail interpreted as untrusted, no attachment/HTML/network execution.
- Public website research live cloud DNS blocked; static HTTP extraction is narrower than real browser operation. Live email connector, real send, general mouse/keyboard and signed-in browser, remote sync, native Android local LLM and live voice calls not implemented or verified.
- The optional Windows model requires local CPU/RAM and one verified ~520 MB download, reused if present. No paid API or mandatory cloud. Local service must be running for schedules. No external messages, no payments, no real private data used in QA.
- GitHub private repository creation and push await secure owner sign-in/actual write authorization. No repo or source publication is claimed.

## Native acceptance next

Run `runtime\python.exe -m desktop.windows_acceptance --confirm-synthetic` from extracted portable folder on a confirmed Windows x64 test device; use explicit optional action labels only if an interactive owner wants that test. Test actual approved file/goal workflow with isolated synthetic data before upgrading an existing install. Test Android install, startup, app intent handoffs, opt-in notifications, call/voice compatibility and STOP on real device. Never confuse simulated transport tests with live device execution.
