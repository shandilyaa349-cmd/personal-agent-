# Frontend API trust-boundary hardening

Reference: BrightPitch production-grade software guide, frontend TypeScript strict rule and automatic regression gates (existing Next.js / React / Tailwind retained; no new UI library or cloud dependency). Base source ece17cadeef2c27838ac6acd7e7184780bbffb84.

## Reproduced before
On Windows, the exact original page.tsx request function (extracted and TypeScript syntax stripped only) was executed using real Node 24 HTTP calls to a synthetic loopback server. Four behaviors were reproduced:
- HTTP 200 malformed dashboard accepted into typed UI state; real tasks.filter operation throws TypeError.
- Fresh health stopped=true masked by earlier dashboard stopped=false via the original precedence expression.
- A synthetic POST with bearer and body followed a 307 outside the intended /api/ namespace.
- An absolute same-server URL outside /api/ received an authenticated request.

No actual credential, private content, external host, or owner data was involved. The redirect/absolute URL test is a defensive boundary finding; no identified existing production caller exploits it.

## Repair
- One shared JSON request helper for page.tsx and project-import-panel.tsx. Require a relative /api/ route after normalization; reject absolute, non-API, fragment/control/backslash and out-of-namespace traversal targets. Same-origin mode, no-store, redirect error: caller options cannot weaken local transport. Preserve authentication and backend string error detail; reject successful non-JSON/invalid JSON.
- Runtime guards on health and dashboard top-level fields and nested renderer-consumed records, while optional known fields and additional backend metadata remain compatible. No claim of validating every JSON endpoint; other typed endpoint contracts retain their existing behavior.
- A STOP observed in either health or dashboard is respected until both current observations agree resumed. No backend permission model was weakened.
- No new libraries or dependency lock changes. The new Node test suite is explicitly added to existing web CI; the existing real Chromium workspace smoke has additional malformed-dashboard and STOP regressions.

## Local acceptance (Windows)
- 3 new Node contract tests plus 10 existing chat-stream, chat-followup and PWA tests: **13/13 passed, 0 skipped**. The integration test uses a real loopback HTTP server and validates request counts, synthetic bearer policy, malformed success-body errors, no redirect forwarding, and no outside-API request.
- Strict TypeScript (`tsc --noEmit --incremental false`) passed with existing installed dependencies and 512 MiB Node heap ceiling.
- Actual FastAPI in a disposable synthetic store generated 7 tasks, 1 memory, 12 events, 1 artifact, 1 schedule, 1 workspace file, 1 goal; actual health and dashboard projection passed frontend guards. Fixture JSON SHA-256 4a646e0c5cc241ea1d98a40e353fe198a7aaaabed2432da68c5f2b966bc3a73d.
- Windows available RAM was 1.68 GiB during setup; did not launch a competing browser or rebuild the live app. New Chromium regression is registered in existing hosted browser job; not executed locally. Hosted CI / full Next build / browser acceptance must be observed separately.

## Scope
This is the smallest shared transport/boundary improvement, not a full UI rewrite or a claim of Dot parity. Local app runtime and its owner data were untouched.
