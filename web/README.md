# Personal Agent web

Original private, responsive local workspace. Strict TypeScript / Next.js static export / Tailwind CSS. No remote assets, no third party API calls, no browser-based microphone recognition. Voice orb is visual status only in this build.

## Build

Use Node 20.9+ and npm, run `npm ci` then `npm run build`. The static output is `out/`. Launch the local FastAPI server from the project root; it serves the output alongside the same-origin API. Open http://127.0.0.1:8765 and enter the access token stored by the local server. Do not copy the token into a URL or send it to another site. Closing/reloading the browser discards the token from memory; stored tasks remain in the local backend.

## Features
- Real task submission with idempotency key, persisted tasks and verified results.
- Emergency pause/resume, approval confirmation and cancellation.
- Explicit memory management, search over recent displayed memories, and deletion of memory entries (task/activity history can remain).
- Activity and scheduling status.
- Optional local Ollama or llama.cpp text-only draft button when configured in backend; no tool execution based on model output.
- Responsive interface with desktop navigation and mobile bottom navigation.
- No cloud voice API, no unrestricted computer/browser execution, no invented successes.

## Tests

Running `npm run build` includes strict TS validation. Browser smoke test uses Python Playwright and Chrome Headless Shell against a real test FastAPI instance and disposable data directory; set CHROMIUM_PATH to a compatible executable if needed and run `python web/tests/browser_smoke.py` from the project root while port 8765 is unused. No user data or external accounts are required. Check the actual reported outcome, not only the presence of this test script.

## v0.2 additions
- Structured multi-step workflow composer (1–8 commands) with exact target preview, approval, step status and results.
- Local generated-file list and authenticated downloads.
- Daily briefings scheduled in UTC; cancel them on the Tasks page.
- Supported individual commands include `Document: Title\nBody`, `Email draft: Subject\nBody`, `Research: https://example.org`, `Open app: calculator`, and `Daily briefing at 09:00 UTC`. Use a literal newline after a document or email title.
- Research and supported desktop launches require explicit approval, and outcomes are reported by the service. Email drafts never send; open app workspace targets the generated-artifacts directory only. No arbitrary control, external mail sending or background website automation.

## v0.3 conversation workspace
- Original responsive layout, conversation-first composer, verified result cards, quick command shortcuts, capability status indicators and a timeline that refreshes every three seconds.
- The workflow composer also creates one-time or recurring goals; approval shows the exact steps and recurrence. Goal run history and cancellation appear in Tasks.
- Files contains generated artifacts and the app-owned workspace file registry, with explicit approved read/create/list commands. Local imported EML inbox is read-only and approval-gated; it is not Gmail or a live external account.
- Browser STOP can be invoked while another UI request is busy; a dispatched external action cannot be recalled.

## v0.4 workbench
- Local Inbox & Chat with separate sessions; create, search, rename, archive, unarchive and delete. Messages persist even when optional model inference is unavailable. Chat never runs tools; "Prepare as task" transfers the text into the existing command composer.
- Private editable profile, live service diagnostics and authenticated connector registry / reviewed built-in skill previews. Skills go into the workflow composer for explicit approval.
- Isolated browser fixture lab requires optional Playwright and a local Chromium executable. It offers a fill-only preview, then a time-bound approval for a synthetic local submission, not actual external websites or account automation.

## Streaming chat and local PWA
- Live response text is provisional until the backend verifies a terminal SSE result. Cancel, switching sessions, leaving Inbox and emergency STOP interrupt the active response; the saved history is authoritative.
- A supported browser can install the local app. The service worker caches only the public offline fallback page; no credentials, conversations, authenticated API responses or model text are stored in browser caches. Reload requires the local token as before.
- Phone access is a separate secure pairing/transport task; installing a PWA does not make a loopback service accessible on another device.
- The scoped public URL reader presents canonical target preview and exact one-time approval; fetched text remains inert and untrusted.

## Private memory controls
- Inspect encrypted saved memory with creation/update timestamps, revision, active retrieval status and source task ID only when matched to an explicit Remember task. Legacy entries without matching tasks are labelled unverified; no provenance is invented.
- Edit or enable/disable requires exact owner confirmation and the current revision. Disabled records stay inspectable but are excluded from active search and List memories, including scheduled local workflows. STOP blocks edits/status changes.
- This is private explicit-memory management, not automatic extraction from chat. Edits/deletion do not rewrite previous task results, chat history or other independently created artifacts. Search returns up to 100 matching records from a bounded scan.
- Regression: 30 local API/engine tests (including 5 new controls tests), actual Windows Chromium memory workflow test, production Next build and typecheck passed. Synthetic data only.
