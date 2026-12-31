# v1.3 owner authentication and security monitoring acceptance

Baseline: `55c04d8153d70c8d96b7f13fe8fab3314f7d28aa`. Disposable Windows source worktree; no deployed app, real credentials, existing apps or remote refs modified. The test interpreter reused the previous project's portable dependency runtime, but imported and tested this isolated source.

## Implemented

- Current trusted-origin and master bearer rules preserved. Rejected owner auth requests share a 10-rejection/60-second process-local boundary; the eleventh and subsequent rejected requests receive HTTP 429 and `Retry-After`. Valid owner credentials are never locked out by invalid requests. This is an application route boundary, not a packet-level or authenticated-operation rate limiter. Invalid requests are still checked to distinguish valid owner access.
- First rejection and first rate-limit event each window generate one encrypted, static owner activity alert, no token, IP, origin string, path or request body. Existing HMAC snapshot exports include these events. Owner alert-persistence failure count is visible, but does not permit an invalid request.
- Optional browser credentials are independent, short-lived local owner credentials: explicit master-authorized issue, random secret held only by recipient and SHA-256 digest in current process, 60–28,800 s lifetime, 16 concurrent credentials maximum. Master may revoke any; session may revoke only itself and may not mint another. Expiry and restart invalidate session credentials. A credential already authorized for an in-flight operation is not recalled by revocation. Master compatibility remains intact.
- `/api/security/status` is owner-authenticated and `no-store`; shows observable counters, redacted session metadata, bounded recent alert metadata, exact loopback-device grant scopes and state, private phone inventory only when active, and current redacted connector vault metadata. No device labels, public key, private key, pending approvals or bearer are returned. This is a grant inventory, not proof a phone or device is connected.
- `web/app/security-monitor-panel.tsx` provides current owner-only status and explicit exact-session revocation confirmation. Parent integration and actual browser UI acceptance are separate from the backend evidence below.

## Actual acceptance evidence

Executed source tests on the user's Windows laptop via previously packaged Python dependencies with unittest discovery (isolated temp roots, OS-assigned actual TCP loopback sockets; no public-facing service): `test_audit_snapshot.py`, `test_device_pairing.py`, `test_connector_access.py`, `test_credential_vault.py`, `test_auth_monitor.py`.

**23 total, 22 passed, 1 platform skip, 0 failures in 17.616 seconds.** The platform skip is the existing non-Windows-only credential vault test; actual Windows DPAPI round-trip passed.

All four new tests passed: three actual Uvicorn HTTP acceptance tests (auth rejection/origin and throttle, durable signed audit and restart; actual Ed25519 enrollment, explicit revocation and subsequent challenge denial; master issue and authorization, cross-session denial/self-revoke/master revoke, expiry via controlled monotonic clock, restart invalidation and capacity), plus concurrent in-process HTTP test: 20 rejected requests exactly 10 HTTP 401 and 10 HTTP 429 with exactly 2 failure alerts. Real socket listeners were closed and their server threads joined. No public requests, model calls, actual accounts or live phone.

No claim of general multi-user account auth, real physical phone acceptance, independent native/browser UI acceptance, tamper-proof database history or hosted CI from this isolated subtest. Integration must verify web surface and compatibility independently. No secrets are printed in test output.
