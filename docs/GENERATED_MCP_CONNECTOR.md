# Deterministic generated MCP connector (F12, bounded scope)

The owner can enter an exact local specification in Settings → Reviewed MCP manifests. Example:

```text
connector: sample-catalog
auth: none
tools: list, metadata, read
record apple: Approved apple note
record mango: Approved mango note
```

The strict compiler accepts only this grammar (1–8 records, unique IDs and approved read-only operations, bounded literal data). It does not interpret free-form commands, use a model, read arbitrary paths, accept external endpoints or credentials, or generate executable code. It creates a deterministic v2 manifest with explicit no-auth configuration, a fixed source-pinned local stdio transport, exact input/output schemas, and expected result SHA-256 test vectors for *every* permitted record/tool pair. The ordinary v1 manually reviewed manifest preserves its prior digest and behavior.

The preview does not execute or install. The owner reviews the exact generated manifest and test contract then approves disabled installation using a one-use exact-manifest ticket. The persisted manifest is encrypted and rebuilt on read; generated test vectors must match the same manifest digest. A separate exact approval launches the actual local MCP child, verifies initialize/discovery/ping, and checks each generated test against independent host output. An additional enable approval is required after tests succeed. Each read has a separate exact scope approval. Stop, replay, altered scopes and unknown records fail closed.

## Actual acceptance (Windows source checkout)

The new integration test uses an actual loopback HTTP server, real TLS-free owner-authenticated localhost API, a real fixed subprocess and MCP JSON-RPC. Six preceding connector tests plus three new tests passed (9/9). The generated example uses 3 records/3 tools and produces 7 independently compared test receipts; actual scoped read returned the approved mango text and SHA-256. Disabled-before-test, exact draft mutation/replay, prohibited URL/command/auth directives, unknown record denial, persisted encrypted manifest and test receipt after reopen, and STOP-invalidated pending review were exercised. Local content is a synthetic owner-owned fixture; no remote provider is claimed. TSX syntax was validated without launching another browser. The existing hosted Chromium master workbench acceptance now includes the generated manifest flow; its run remains pending.

Scope is a real safe connector-specification builder for the single bundled read-only local profile only. It is not arbitrary connector creation or external OAuth/provider verification. No external account or credential was accessed.
