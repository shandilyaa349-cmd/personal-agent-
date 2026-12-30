# Personal Agent OS v0.6 — architecture

Original local-first assistant, inspired at high level by the submitted Muse/Dots/Craft reference. The target catalog is independent; no proprietary source, branding or hidden service has been copied. Continue existing v0.5 local candidate (3e1a1dbd4ae6673a7bb3b4eabc4e99842a171f42) derived from verified public development/v0.4-core 60cb19b. Do not replace the installed v0.3.1 until a separate acceptance/backup and explicit upgrade.

## System flow

```text
Windows/localhost PWA owner UI
   | bearer + origin + TrustedHost, no-store
   v
FastAPI owner API (loopback only) -- durable control lock / STOP
   |-- Session store + local llama.cpp/Ollama streaming (drafts only)
   |-- Existing task engine + SQLite lease/scheduler + approved generated artifacts
   |-- Two deterministic specialist workers (encrypted typed jobs/results)
   |-- Memory provenance, revision CAS, per-entry disable, local profile
   |-- Public HTTPS reader (exact URL approval, DNS/IP pin, TLS, inert text)
   |-- Owned Chromium fixture (deny-only proxy, exact routes, screenshot, owner lease)
   |-- Owned native Windows editor (exact target + one-write authorization)
   |-- Fixed bundled MCP stdio subprocess + exact approved schema
   |-- Reviewed immutable declarative skill manifest -> normal workflow preview
   |-- GitHub read-only public/exact-vault adapter
   |-- DPAPI CurrentUser credential vault (outside conversation database)
   |-- Local signed Ed25519 device read grant (no phone transport)
   |-- Resource inventory metadata (OS visible capacity, not quotas)
   |-- Offline maintenance CLI (registered text export & disposable reset)
   v
Persisted results + audit evidence; explicit user verification
```

Storage: SQLite in an app-owned private data root, existing encrypted task/conversation/memory/artifact metadata, additive schema for specialist job/run leases, memory metadata and reviewed skills. Credential secrets use separate Windows OS-protected storage. Existing task/job worker persists UTC due times and local-only recurrence. Two bounded specialist threads perform pure typed operations, not autonomous unrestricted model tools. A worker process or OS crash may repeat read-only computation after lease expiry but permits one persisted result per occurrence; no automatic external actions.

## Independent authorization

The draft model cannot grant or execute arbitrary tools. User action is checked against exact allowed capability, scope, ID/path and one-time expiring approval where required. High-risk external sending, arbitrary browser/desktop activity, terminal and generic filesystem are not enabled. STOP and resume are serialized and STOP invalidates sessions, local worker leases, browser and native editor scopes, connector approvals, and atomic stored pairing/MCP challenge epochs. A failed local cleanup leaves STOP active; retry cleanup before resuming. Already dispatched external effects cannot be recalled.

## Real capabilities in this batch
- Actual local Qwen streaming, cancel, persistence through process restart.
- Actual browser fixture viewport screenshot, DOM operations and exclusive owner-control lease through local dashboard; exact approved HTTPS inert reader separately handles external public pages.
- Owned Windows editor with direct native child control verification; not a general Windows app automation platform or screenshot/capture service.
- Actual bounded local worker threads and restart-safe job results; no claims of autonomous distributed AI teams. Background jobs require running laptop.
- Actual bundled fixed-process local MCP handshake/list/call using legacy 2025-11-25 protocol. No arbitrary MCP servers or executables. Reviewed custom skill import is data-only.
- Real Windows DPAPI vault; public GitHub metadata connector live; authenticated external account not provisioned.
- Real CPU/RAM/disk counters; no hardcoded capacity. Local PWA caches only public offline shell. Device pairing tested only on loopback with exact scopes; no remote phone gateway.
- Offline registered workspace export and confirmed crash-safe disposable reset. Ordinary production data reset is not enabled and never executed.
- Android native source retains foreground offline STT/TTS and approved ACTION_DIAL / opt-in CallScreening; real phone and current candidate compilation remain release blockers.

## Deployment / free-first
Python/FastAPI/Uvicorn, React/Next.js static local UI, SQLite, local CPU model, Playwright optional actual Chromium for owned browser, native Windows APIs, Android Kotlin/Compose. No required paid API, cloud inference, subscription or public server. Windows test laptop has ~8GB visible RAM; keep browser/worker/model concurrency bounded. A future remote worker needs actual authenticated private transport, per-device authorization, OS/container isolation, key storage, egress controls, measured resource budgets and physical acceptance before enablement. See SECURITY_BOUNDARY.md and RESOURCE_REPORT.md.
