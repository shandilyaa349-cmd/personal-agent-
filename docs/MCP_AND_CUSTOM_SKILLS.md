# Reviewed local MCP and declarative custom skills

## Implemented boundary

This module implements a narrow MCP **2025-11-25 legacy handshake** client and bundled synthetic fixture server using real newline-delimited JSON-RPC 2.0 stdio framing. It follows the protocol's [lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle), [stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), and [tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) interfaces. The later stateless protocol is not implemented; do not represent this as universal MCP compatibility.

The app starts the exact bundled server source file with its fixed Python interpreter and isolated flags, no shell, arbitrary executable, server URL, workspace root, user path, plugin installation, external network, secrets or credential environment. Only the Windows system-root variables needed by the child are retained. The server can return only its own packaged synthetic fixtures. It does not inspect the user's file system, body of conversations, vault or accounts. This is reviewed trusted local code, **not an OS sandbox for untrusted executable MCP servers**, and no mechanism installs/runs such servers.

The client independently verifies server name/version, protocol version, capabilities and the exact reviewed tool schemas before each approved call. Inputs are exact enum/empty arguments; outputs, framing, concurrent child count and lifetime are bounded. It accepts no server-initiated requests or tool execution directives in output. STOP increments a persistent epoch; prior approvals become invalid even after resume; a live stdio operation checks this epoch and kills/reaps the child on cancellation or timeout. A one-time approval is bound to this app instance, the exact operation and arguments; expires after 120 seconds; not a reusable connector grant. Paired device scopes cannot authorize these routes.

## API

All routes require the existing local owner bearer authentication; no additional public listener is created.

- GET `/api/mcp/discover`: real owner-requested handshake and tools/list. Reports only bundled local synthetic scope.
- POST `/api/mcp/preview`: body `{"name":"workspace_fixture_read","arguments":{"fixture_id":"sample-note"}}`. Returns exact reviewed call, scope and one-time approval ID, no execution.
- POST `/api/mcp/call`: same exact input plus `approval_id` and JSON boolean `confirm:true`. Launches reviewed server, verifies registry, calls exact approved tool, returns real bounded synthetic output. A second use fails. No file path, server URL, credential, or generic command parameter exists.
- Tools: `workspace_fixture_list` with empty arguments; `workspace_fixture_read` with exact enum `sample-note` or `sample-checklist`.

## Custom declarative skills

POST `/api/custom-skills/review` validates an immutable-version manifest, returns review token and SHA-256 digest. Example:

```json
{"schema_version":1,"skill_id":"meeting-notes","version":"1.0.0","title":"Meeting brief","description":"Prepare local meeting notes","steps":["note","document","email_draft"]}
```

Only these predefined step identifiers plus `review_reminder` are accepted (1–3 steps). No arbitrary prompt, code, script, shell, URL, file path, MCP tool ID or extra fields. POST `/api/custom-skills/import` with identical `manifest`, review `approval_id` and `confirm:true` stores it encrypted in the local DB, without executing it. Existing versions cannot be overwritten; import a new version intentionally. GET `/api/custom-skills` lists saved metadata. POST `/api/custom-skills/{skill_id}/{version}/preview` with title/body renders known local workflow commands, validates each against existing planner and returns `executed:false`; the owner must separately review and submit exact commands through normal workflow authorization. An unsent email draft is not an email send. The API never parses or executes arbitrary SKILL.md, remote repositories, downloaded binaries or executable skill files. The v0.6 integrated dashboard now provides explicit discovery, exact MCP call approval, versioned skill review/import and workflow preview; actual Chromium local fixture UI acceptance passed.

## Evidence and limitations

Automated tests launch real stdio children, perform the actual initialize/list/call protocol, validate owner auth and exact review, fail closed on schema drift, unknown tool, invalid input, replay, restart, expiry and STOP. Tests exercise direct raw JSON-RPC against the independent bundled process, inspect fixed child argv and intentionally minimal environment, and verify cancellation reaps it. Custom skill tests cover manifest validation, exact review digest/version, persistence, preview-only behavior, cross-scope denial and STOP invalidation. These are local synthetic fixture integration tests, not remote MCP server, external account, real business data, generalized tool execution, or OS-isolated third-party plugin tests. No authenticated external connector or arbitrary terminal/file tool is added.
