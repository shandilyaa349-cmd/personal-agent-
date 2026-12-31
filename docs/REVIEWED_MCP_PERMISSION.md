# Reviewed MCP permission inventory and revocation

Previously the unified Settings > Permission controls inventory omitted installed source-pinned MCP manifests. They had a dedicated tool screen and immediate disable action, but no unified server-reviewed disable.

- Inventory now includes reviewed MCP connectors, current enabled state, declared tools and authorized record IDs. It does not request record contents or model context.
- The owner receives a server one-use disable preview with exact ID, current manifest digest, state revision, enabled state, declared tool/record scope, canonical payload hash and TTL. No action occurs during preview. Server verifies exact scope, monotonic expiry, review epoch and state revision before disabling.
- Confirmed revocation increments state revision, clears tested revision and makes prior reads and approvals unusable. A later enable needs fresh tested revision and separately reviewed authorization. The immediate owner-only disabling endpoint deliberately remains usable during STOP for a safety reduction; it never grants a scope.
- The unified UI reports confirmation only when the server returns disabled with the expected next revision. Real-browser acceptance extended to verify inventory/cancel/review/disable and backend denial.

## Verified on Windows

Eight actual Python tests passed, no skip or failures. New actual authenticated loopback HTTP test launches source-pinned MCP subprocess, reads the reviewed record once, previews revocation without mutation, checks exact scope and digest, rejects missing/tampered/false confirmation, disables, denies prior read and replay, requires fresh retest, rejects stale revision after re-enable, confirms STOP invalidation plus immediate restrictive revocation, and confirms disabled state after restart and preserved read receipt. Existing skill exact review, monotonic expiry and prior MCP acceptance pass.

Full TypeScript typecheck passed with existing shared dependencies. The extended browser smoke is prepared for hosted browser-lab; not executed locally. No live account or external MCP server. I01/I07 remain partial for broader permissions and standing-rule coverage; this is a complete supported local-record MCP inventory/review scope, not a universal permission engine.
