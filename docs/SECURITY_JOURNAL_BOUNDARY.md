# Local security audit and provider boundaries

## Tamper-evident audit journal

The engine opens an authenticated append chain, with separate signed head and
HMAC-linked records, inside the existing event transaction. Existing events are
sealed as legacy baseline at first migration; their pre-migration integrity
cannot be proven. Each new event binds its exact ID, type, timestamp and
ciphertext digest, not the private decrypted content. The owner-authenticated
ASGI middleware records mutation request outcomes only as method, fixed route
template, status and timestamp. These HTTP status records are not proof of an
external side effect. Unauthenticated traffic remains governed by the existing
bounded authentication alerts, not an unbounded request journal.

The owner-only status endpoint verifies the complete chain and event coverage
(up to the explicit 100,000 record ceiling) and exposes recent redacted
operation metadata, an authenticated checkpoint, and integrity status. The
checkpoint can be downloaded and independently kept outside the workspace.
Verification compares the prior exact authenticated chain prefix, detecting
rollback/truncation against that prior receipt. Invalid chain, event mismatch,
missing head, mismatch, capacity, and append errors cannot be silently reported
as valid. Emergency STOP and safety controls remain available even if audit
storage is corrupt. Backup refuses an invalid chain and restores a valid
authenticated chain. Full reset uses a fresh workspace/key, so prior
checkpoints are not valid for that new history.

No request body, response body, raw URL, caller IP, query, bearer, external
credential or task message is included in the redacted journal. The same
workspace key protects audit records, so this is tamper evident against DB-only
modifications, not immutable against an administrator holding the key. A
complete rollback of both the DB and checkpoint can only be detected by an
independently preserved later checkpoint. No externally anchored timestamp,
cloud ledger, or permanent immutable storage is claimed.

## Prompt / transport isolation

Both optional loopback providers now place the fixed trusted policy in a
separate provider system field. User-supplied context stays in untrusted user
text. Structured tool and function calls or tool finish status are rejected in
the sync and streamed response parsers, even with a plain-text field present.
The local llama.cpp transport rejects any prompt or reply containing the exact
configured transport credential. Streaming retains a potential credential
prefix across packet boundaries, rejecting an exact echo before it is yielded.
A model's text is never dispatched as a tool. The separate existing exact
owner approval mechanism remains the only path to execute any proposed action.

This does not claim a language model always obeys prose instructions, nor
general live-provider red-team coverage. Adversarial tool-like output tests
used explicit synthetic mock transports; no real model or actual user
credentials were accessed.

Actual Windows tests: 4 new audit tests including native Uvicorn TCP,
authenticated HTTP/event coverage, tamper detection, migration, STOP, encrypted
backup and detached rollback check; 4 new local-model protocol tests including
separate trust roles, tool-shaped responses and split credential echoes.
Existing backend regressions are tested separately. The Settings UI adds
owner-only verify, downloadable checkpoint and compare workflow; exact
integrated browser acceptance remains a separate gate.
