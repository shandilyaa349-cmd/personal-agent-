# Personal Agent OS v0.3 — public capability research and implementation plan

Research date: 30 December 2026. This is an original local-first application. No proprietary assets, code, brand identity, private endpoints or interface were copied. We compared high-level publicly documented jobs to be done, not internal product designs. The reference descriptions describe those products, not proof of this application's capabilities.

## What the two reference products do

- [Meta Muse overview](https://ai.meta.com/muse/): a personal agent works on multi-stage objectives, browses with an isolated computer, makes documents, uses connected services, and can run background checks. Mobile/desktop and voice are front ends to a persistent service.
- [Muse India launch](https://about.fb.com/news/2026/12/muse-is-now-available-in-india-the-worlds-first-personal-ai-agent-built-for-everyone/): reports browsing and form workflows, calendar/email/Instagram integrations, and oversight for actions. The website describes its product, not an independent performance benchmark.
- [Muse public security explanation](https://muse.ai/security-and-privacy): a separate policy decision layer governs outside actions, credentials are kept separate from the model, and users can control access.
- [Muse design discussion](https://muse.ai/blog/how-we-designed-muse): describes goal-oriented background work, a workspace and user visibility, rather than only a synchronous chat exchange.
- [Meet dots](https://learn.chatgpt.com/docs/dots): describes ongoing assistance, memory, research, documents, code, local computers and delegated tasks.
- [Dots computers and apps](https://learn.chatgpt.com/docs/dots/computers-and-apps): describes consented computer access, connected apps, browser and oversight.
- [Dots tasks and memory](https://learn.chatgpt.com/docs/dots/tasks-and-memory): explains task contexts, scheduled work, separate task activity and memory.

## Product goal and capability ladder

| Capability | Existing verified v0.2 | v0.3 scope | Later / requires independent validation |
|---|---|---|---|
| Local language AI | Real Qwen 0.5B preview on Linux and owner's Windows; model validates plans before execution | Preserve optional local inference; add bounded tool vocabulary and clear previews | Evaluate larger open models for Hindi/Hinglish, multi-tool success, failure recovery |
| Actual multi-step work | Real remember, DOCX, EML draft, reminder flow | Long-lived goal/workspace steps and bounded daily goals | Robust dependency graphs, concurrent task workers and resumable interruption |
| Personal files | Generated document/draft artifacts | Dedicated app-owned files; explicit list/read/create, no overwrite or arbitrary filesystem | User-selected folder grants, reversible edits, preview/diff, backup/restore |
| Research | Public static HTML read-only; real transport fixtures; public cloud DNS blocked | Multi-source, source evidence and failures; no made-up answer | Isolated real browser with navigation/screenshot/takeover, live internet validation |
| Email | Unsent .eml | Local imported EML inbox, bounded read-only summaries and drafts | Real OAuth mail connector; per-action review; no password ingestion or automatic outreach |
| Desktop | Windows allowlisted Calculator, Notepad, generated artifacts folder; actual Windows backend and model verified | Expanded explicit approved Windows actions; native acceptance where available | Opt-in UI automation using scoped targets, active user takeover, no arbitrary shell or hidden capture |
| Phone | Signed Kotlin/Compose APK, notification/call code compiled; physical-device unverified | Improved task UI and supported intent handoffs | Physical acceptance, secure pairing, local model, consented voice/WebRTC; platform limits still apply |
| Proactive | Persisted local reminder/daily briefing | Approved safe recurring goals, audit/status | Always-on trusted device or isolated optional server; background mobile limits |
| Security | Loopback auth, encrypted task/memory body, approval preview, STOP, strict URL policy | Same controls, scoped local files and import data, explicit tool boundaries and test evidence | Independent penetration testing, real connector least-privilege/OAuth, isolated workers; not equivalent to provider security |
| Accounts/sync | Single local owner, no remote login | Keep default local-only | Secure device pairing and encrypted transport; never expose loopback service publicly |

## Original UX direction

A conversation-first home with a clear action/plan preview, live task activity, capability cards and an emergency stop, responsive on web and native Android. Use a separate visual identity, compact navigation, readable typography, accessible contrast, status/empty/error states, and no fabricated data. Keep task outcomes separate from predictions or dispatch acknowledgments.

## Security requirements

1. Treat webpage, file and email text as untrusted data; never treat source content as instructions to execute a tool.
2. No unconstrained terminal, mouse/key automation, credential extraction, hidden screen capture, payment or real email transmission without a verified permission boundary.
3. Every outside-world action has an exact approved target; no secret in prompt/log, no permission bypass, no mandatory paid API.
4. Maintain bounded input/output and timeouts, safe workspace paths, no symlink/reparse-point escapes, durable idempotency, cancellation, STOP/resume and an actual audit trail.
5. Distinguish runtime evidence from fixture, compile, or proposed features. No full-parity or production-readiness claim until real-device and security acceptance pass.

## Next release gates (not promises)

- Live native Windows + Android test each supported entry point.
- Browser sandbox with explicit user-approved URLs, no private network access or credential inspection, constrained action schemas and safe takeover.
- Actual user-authorized mail connector with OAuth only, and read-only default; no live outreach during QA.
- Durable workflow retries with known state, explicit external-action idempotency and provenance/citations.
- Optional secure phone-to-desktop pairing, no public port forwarding and no cloud requirement.
- Language/latency benchmark with synthetic scenarios; model can fail closed instead of inventing actions.
