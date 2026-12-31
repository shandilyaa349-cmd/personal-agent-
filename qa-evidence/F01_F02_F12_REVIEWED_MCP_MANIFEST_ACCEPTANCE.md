# Reviewed configurable MCP manifest acceptance - F01/F02/F12

Source base d2cf18f; Windows detached QA worktree with a fresh temporary app data directory. No remote account, public API exposure, secret, existing app state or external network was used.

## Actual local execution
A real temporary loopback HTTP Uvicorn app accepted a private owner-authenticated connector manifest with two non-sensitive local test records, three individually selected read-only tools and one exact source-pinned server profile. It persisted the encrypted manifest disabled, refused pre-test enable and pre-enable calls, and executed an actual fixed MCP 2025-11-25 stdio child for owner-reviewed initialization, schema discovery, ping and all three read-only tool tests. The child process was reaped. The owner separately enabled the tested state revision, then approved a specific record read and metadata read; actual data and SHA-256 were independently verified. Replay, changed approved record ID, STOP/resume stale approval, disable and restored state invalidated access. Registry listings excluded raw records and credentials. A separate real subprocess check verified the tool allowlist, cancellation cleanup and source pin mismatch rejection.

- 22 targeted tests passed in 34.501 seconds (new acceptance, MCP regression, reviewed connector builder, registry and previous actual HTTP MCP journey).
- One new actual private HTTP-to-stdio connector acceptance passed (includes three actual tool tests and two individually approved actual reads).
- Wrong output fault injection was separate from real execution and rejected.
- Non-emitting whole-web TypeScript check passed with bounded memory. Browser UI smoke has been added to the existing hosted integrated workflow; it has not run in this detached worktree.

## Boundary
Only the checked-in local_records_v1 profile may launch using the existing fixed local interpreter. No user executable, arguments, shell, path, URL, environment variables, credential, file system or network access is supported. The actual reviewed dataset travels only over the bounded private child stdin handshake, never process arguments or environment, and result content remains inert. Separate owner review gates install, health test, enable, exact reads and disable; restore disables and retests before enabling. Source pin validation checks the trusted bundled script before launch; it is not an OS sandbox or a claim of arbitrary third-party MCP support. External authenticated servers, additional profiles and general executable/plugin registration remain unsupported; do not mark all F01/F02/F12 acceptance criteria green solely from this scoped evidence.
