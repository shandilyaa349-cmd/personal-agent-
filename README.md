# Personal Agent OS v0.4 — local-first personal assistant

An original Windows + Android and responsive web assistant inspired by publicly documented personal-agent capabilities. No paid API, compulsory cloud service, private third-party API, root access or copied branding. This is a tested functional beta, not full Muse/Dot parity or a production/security certification. Keep the previous installation until the new version passes your device acceptance. v0.3.1 supersedes the first v0.3 Windows package by fixing a STOP race in multi-source research; the Android APK remains v0.3.0.

## Windows and web

1. Extract the complete portable Windows x64 ZIP into a new folder; close any prior launcher first. Keep a backup of the private app data if important.
2. Double-click `Start_Personal_Agent.cmd` (no external Python/Node setup). Browser dashboard is local at `http://127.0.0.1:8765/`. The terminal displays the private token file location: open it and paste only into the local dashboard, never in chat or other websites.
3. Optional real local AI: close the standard launcher, then `Start_Local_AI.cmd`. The first run asks before downloading ~520 MB of official pinned llama.cpp runtime and Qwen open weights, verifies hashes, and uses an authenticated loopback model. Already verified model files are reused. Actual v0.2 Qwen planning was verified on the owner's Windows laptop; v0.3 package needs its own native-device acceptance.
4. Keep the terminal and computer running for background goals and reminders. Ctrl+C stops the owned server. Do not expose the local API or its token to the public internet.

## Give an instruction; approve the exact plan

- `remember: I prefer morning interviews`; `list memories`; `note: My weekly plan`
- `document: Meeting agenda` followed by a new line and the actual body (DOCX output);
- `email draft: Interview availability` followed by a new line and body (unsent EML file, no delivery);
- `remind me in 1 minute: Review agenda`; `daily briefing at 03:30 UTC` (09:00 IST).
- `workflow: remember: I prefer mornings; note: Review weekly tasks; remind me in 1 minute: Review notes`
- `workspace create: projects/plan.md` followed by a newline with exact text; `workspace list`; `workspace read: projects/plan.md`. Only registered generated files in the app's private text workspace; no overwrite, arbitrary path, or general filesystem access.
- `research: https://example.com/` or `research sources: https://example.com/, https://www.iana.org/` optionally followed by a newline and question. Approved 2–4 explicit public HTTPS URLs; evidence extraction, not unrestricted browsing. Actual live DNS was blocked on the build computer, so live external research isn't certified.
- `mail inbox` creates and lists the app-owned `mail_inbox` folder under the private data folder. To use it, manually copy an exported plain-text `.eml` file of up to 256 KiB to that folder. `mail read: example.eml` previews the approved message; content is untrusted, credential-like lines redacted, HTML and attachments ignored, no external account or real mail transmission. Use `email draft:` to create an independent unsent response file.
- `open app: notepad`, `calculator`, `paint`, `charmap`, `workspace` (generated artifacts), or `files` (private text workspace). Each needs exact review; Windows program dispatch is not proof of visible UI success, and missing apps fail.

Use the goal composer for a one-time objective with 1–8 exact steps or a daily UTC schedule restricted to local reads/generated outputs. A recurring goal approval covers the exact listed safe steps, not general external conduct. Recurrence expires after 31 total runs (initial plus up to 30 daily runs), and no more than ten active/pending recurring goals are allowed. Disable future goals whenever finished. STOP pauses new and pending work, but does not undo anything already done. The small local model can propose plans; all commands are independently validated and explicit user approvals remain in force.

## Android native app

Install the separate debug APK on Android 10+. Same package and signing key as earlier version; install as update only if signature matches. The UI includes local task/memory/reminder counts, task filters, ordered checks, voice entry, TXT export, and supported approved intent handoffs for calculator, settings, browser, calendar, timer, maps and dialer. Calendar is an event draft, dialer is ACTION_DIAL only. No hidden call audio or root permission. Native OS notification, WhatsApp RemoteInput, call-screening and voice capability require supported hardware, installed app and user-granted Android permissions. No false claim of physical-device acceptance. Native Android local AI/sync is not integrated; data remains separate from desktop.

## Development and CI

See `docs/MUSE_DOT_RESEARCH.md`, `QA_REPORT.md`, `desktop/README.md`, `android/AGENT_QUICKSTART.md` and the API source.

```sh
python -m venv .venv
# activate, then:
pip install -r local_agent/requirements.txt
python -m unittest discover -s local_agent/tests -v
python -m unittest discover -s desktop/tests -v
cd web && npm ci && npm run typecheck && npm run build && cd ..
python -m local_agent
```

Android: Android Studio, JDK 17, SDK 36/build-tools 36.0.0, Gradle wrapper `testDebugUnitTest lintDebug assembleDebug`. Optional Tauri shell source is not a native installer build. GitHub Actions workflow runs core regression, web build, Windows unit checks and Android build on pushed code; a lightweight scheduled core-only check is configured (subject to account Actions availability and quota). No actual hosted run is claimed without evidence. No external connectors or passwords in source.

## Scope boundaries

Full desktop mouse/keyboard automation, general authenticated browser form completion, authorized live email inbox/sending, secure phone-laptop pairing, native mobile reasoning, background cloud operation and broad commercial-grade agent capabilities still require separate safe implementation and verification. We use a dedicated app workspace and local services rather than claiming provider-level secure VMs. Read `docs/MUSE_DOT_RESEARCH.md` for the roadmap and reference sources.


## v0.4 workbench development batch

Existing workflows plus persistent encrypted sessions, profile, connector/skill registry and synthetic Chromium Browser Lab with exact approval. [Full 86-capability matrix](FEATURE_STATUS.md), [phase report](docs/PHASE_01_REPORT.md) and [CI remediation](docs/CI_REMEDIATION.md). Native v0.3.1 remains live and separate until user accepts v0.4. Browser Lab Playwright/Chromium optional, not in standard portable archive. External accounts unconfigured. See current evidence, not claims of full product parity.

## v0.5 secure development candidate (30 December 2026)

Actual local Qwen streaming and cancellation, tested installable local PWA shell, exact scoped public URL reader, DPAPI credential vault, public GitHub metadata read and local Ed25519 pairing/owner revoke. No public API port, general shell, unrestricted files or authenticated external account setup. Android privacy hardening source is not yet compiled or tested on a physical device. See [acceptance report](docs/SECURE_V05_ACCEPTANCE.md), [credential vault](docs/CREDENTIAL_VAULT.md), and [local pairing boundaries](docs/DEVICE_PAIRING.md).

## v0.6 master-spec development

The new source adds actual local resource diagnostics, bounded specialists, reviewed local MCP and declarative skill import, owner-visible controlled Chromium lease, narrowly scoped Win32 editor, memory provenance/edit/disable, and offline registered export/disposable reset. See [feature ledger](FEATURE_STATUS.md), [architecture](ARCHITECTURE.md), [resources](RESOURCE_REPORT.md), [security boundary](SECURITY_BOUNDARY.md), [live tests](LIVE_TEST_REPORT.md), [reset recovery](RESET_RECOVERY.md) and [release report](RELEASE_REPORT.md). No production install, public API bind, remote phone transport, arbitrary terminal or unrestricted filesystem. Actual phone acceptance and real authenticated external account remain blocked.
