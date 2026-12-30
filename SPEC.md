# Personal Agent OS — new project

Aman's latest instruction is a new, original local-first personal agent, not the existing ANSU AI or earlier Personal AI Communicator app. The product is inspired by the publicly described capabilities of personal agents such as OpenAI Dots and Meta Muse, not their private implementation or identity. No proprietary code or assets, no paid accounts, no mandatory cloud API.

## First executable slice

1. Windows user opens the local dashboard from a reversible launcher; a credential generated independently for that local data directory gates API access.
2. Submit an explicit English/Hindi/Hinglish task such as "remember: I prefer morning interviews", "note: Draft agenda", or "remind me in 1 minute: review inbox".
3. Local deterministic router creates an authenticated, durable task; it stores a memory, writes an isolated note with readback, or executes a scheduled reminder into activity. Unknown or risky tasks are not falsely completed.
4. Dashboard shows real state, history, memory and approvals. Deletion is deliberate. Emergency stop pauses future operations and persists across restarts.
5. Native standalone Android application performs local task/communication workflows, with separate encrypted local memory, only supported notification/Telecom permissions and explicit approval for remote reply. No automatic contact or login, no hidden capture. The Windows and Android stores are separate at this stage, not synchronized by pretending credentials are connected.
6. Test each boundary, including permission/auth refusal, input validation, duplicate requests, restart, stop/resume and completion evidence. Deliver actual Android APK if it builds, Windows launch bundle if validated, source and QA evidence.

## Backlog by capability

| Priority | Feature | Acceptance criteria |
| --- | --- | --- |
| P0 | Local master task engine | Real state persists; known tasks change actual data; unknown tasks refuse; scheduler fires once; pause/resume persists. |
| P0 | Security | Narrow localhost listener, token, host/origin checking, validated inputs, sensitive content refusal, encrypted bodies, explicit deletion approval. |
| P0 | Web/desktop | Static responsive web UI shows actual API data and error states; Windows portable launch/CI instructions. |
| P0 | Android native | Signed debug APK; local tasks and approved notification reply source; no unauthorized or simulated calls/messages. |
| P1 | Optional local language model | Strict loopback model endpoint, bounded response, no execution of model-generated commands; measured inference on suitable host. |
| P1 | Browser/document tools | Isolated browser profile; explicitly approved safe actions only; file sandbox; results independently verified. |
| P1 | Cross-device synchronization | Paired encrypted connection, revocable access, no secret upload; distinct local stores until implemented. |
| P2 | Native model/STT/TTS/WebRTC | Optional model import, device resource limits, consenting participants; actual device proof. |
| P2 | Connectors, proactive goals | OAuth/permission onboarding, verified read-only tools, user approval for messages/commitments, durable jobs and quiet hours. |
| P2 | Production packaging | Signed Windows installer/Tauri + Android release, release gates, no mandatory paid subscriptions. |

## Engineering references

- User-supplied BrightPitch "Production-Grade Software with AI Agents": specification before code, independently owned modules, separate implementation/review, bounded CI, no assumption that vendor free tiers are unlimited. Local SQLite and offline-first are selected because no cloud account or credit card is required.
- [Craft Anything](https://github.com/storytold/craft-anything), clean-room Study → Build → Check → Ready method; public repo commit 233d946231119c46c39a2cd42844085d8780b8a5 inspected, official Linux CLI v0.7.0 checksum verified. No code or assets copied from proprietary apps. Actual Craft Anything browser launch result is recorded in QA.
- [Meta Muse public feature overview](https://ai.meta.com/muse/): task completion, persistent context, approval checkpoints, cross-platform interface; no inference of private code or exact feature equivalence.
