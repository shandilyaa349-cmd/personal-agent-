# Optional scoped loopback worker

This is a standalone, free-first optional worker for a private host the owner
has already authorized. It is **not** an unrestricted remote terminal or an
automatic SSH provisioner. Existing Personal Agent OS and desktop owner API
remain untouched.

1. On the intended host, create a dedicated private, local-filesystem directory
   writable only by the trusted service owner. Keep its contents separate from
   the main application data. Use an absolute nested path, not a drive or home
   root. On Linux, create it with mode 0700; on Windows, use an owner-private ACL.
2. Locally generate a dedicated random key using
   `python -m local_agent.loopback_worker keygen`. Store it securely, never in
   shell arguments, source control, chat, or logs. It is separate from the
   laptop owner token and authorizes only this worker's fixed operations.
3. Start the worker on the authorized host:
   `python -m local_agent.loopback_worker --port 8798 serve --directory <absolute-private-path>`.
   Paste the dedicated key into the hidden prompt. The worker binds **127.0.0.1**
   only, with no public API port.
4. For an already provisioned, verified SSH server, the owner may open a private
   forwarding session from the client using the SSH client's normal identity
   verification: `ssh -N -L 127.0.0.1:8798:127.0.0.1:8798 <authorized-host>`.
   Use the same local/remote worker port. No SSH host, account, key, password or
   configuration is provided or created by this software. Leave SSH host-key
   verification enabled. No internet-facing worker endpoint is necessary.
5. In a separate terminal, run
   `python -m local_agent.loopback_worker --port 8798 queue checksum`.
   Enter the dedicated key and a short, non-sensitive task text at prompts.
   Inspect the exact returned plan and SHA-256 before approving:
   `python -m local_agent.loopback_worker --port 8798 approve <task-id> <plan-digest> --confirm-exact`.
   Check the durable result with `inspect <task-id>`. The worker also supports
   `checklist` (no external steps executed), and `stop --confirm-exact` or
   `resume --confirm-exact`.

The worker accepts only exact bounded checksum/checklist operations (not file
paths, shell instructions, credentials, APIs or network commands). Request
HMACs bind method scope, timestamp, nonce and exact JSON bytes; nonce
consumption is durable across restart, expires after the 30-second acceptance
window, and replies carry a separate authenticated receipt. The shared key
is entered per process; this is a small worker-specific capability, not
the desktop owner credential. All endpoints are within that scope.
A request-signature replay, wrong key, stale timestamp, invalid schema or
sensitive text is refused. A queued plan has no side effect until approved
against its exact digest; STOP persists and invalidates pending/approved
work. The fixed background executor operates in short SQLite transactions,
recovers approved work on next process start, and performs no external effects.

The database contains bounded non-sensitive task text, not encrypted at rest;
it must stay in an owner-private directory. There is no general OS sandbox,
protection against another process running as the same trusted host user,
automated process provisioning, arbitrary execution, enterprise key rotation
or automatic key distribution. Use the existing secure owner application for
sensitive work. The client assumes an owner-established encrypted SSH tunnel
for any remote transport. Local Windows tests exercise actual independent
worker/client processes, signed requests, replay after process restart, real
digest and checklist results, persistence, STOP and resume. A real SSH tunnel
to a separately authorized Linux host, service persistence after OS logout,
and external remote host acceptance remain untested.
