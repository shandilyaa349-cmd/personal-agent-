# v0.8 private phone scoped delta sync

The opt-in v0.7 USB-only pinned TLS listener remains unchanged in exposure and pairing: localhost IPv4 port 18787, ephemeral certificate, Android P-256 proof, exact owner grants, no owner token on phone, no LAN/public access, no remote commands. Existing single-read pairing and proof endpoints remain compatible. No phone is connected just by starting a server. See [PRIVATE_PHONE_BRIDGE.md](PRIVATE_PHONE_BRIDGE.md) for owner enrollment and actual authorized USB ADB requirements.

## New signed exact-scope batch

An enrolled phone can explicitly read 1–5 **existing exact** owner-authorized scopes and receive only changed snapshots. This adds no new grant and no wildcard, global task list, conversation discovery, global notification feed, tool execution or auto outreach.

POST `/api/phone/sync/challenge` on the pinned TLS listener:
```json
{"device_id":"<existing public device id>","reads":[{"operation":"status.read","cursor":null},{"operation":"job.read:<granted task id>","cursor":"<prior 64 lowerhex cursor>"}]}
```
The response has `challenge_id`, `reads` (same unique requested scopes sorted lexicographically by operation), `message` (unpadded base64url exact canonical signed JSON bytes), and `expires_at`. Signed claims are `protocol`, `kind:"sync"`, `device_id`, `challenge_id`, ordered `reads`, `expires`, `nonce` and `certificate_sha256`. Confirm the exact claims and compare the certificate pin before signing the bytes using the existing non-exportable P-256 key. The challenge expires in 30 seconds, uses the same bounded pending quota and STOP/revoke invalidation as ordinary reads, and cannot be executed through the ordinary single-read route.

POST `/api/phone/sync/execute` body `{device_id,challenge_id,signature}` with unpadded base64url DER ECDSA signature. The response has `sync:true` and sorted `results`, each containing `operation`, opaque `cursor`, `changed` and `result`. Example unchanged result:
```json
{"sync":true,"results":[{"operation":"status.read","cursor":"<same cursor>","changed":false,"result":null}]}
```

For initial sync, use null cursors; all requested scoped snapshots are returned as changed. Subsequent identical snapshot yields unchanged with no data. A changed or unknown cursor yields the current permitted snapshot and its cursor. Deleted scoped resource returns `{"status":"resource_unavailable"}` and a new cursor. No cursor provides authorization; it is a domain-separated server-keyed HMAC of the exact content, identity, certificate pin and operation, preventing a plain content hash from correlating different device or scope snapshots. The service never stores per-phone cursor history, no credential leaves the laptop, and there is no remote server or polling worker.

Every operation and current grant must validate before any scoped read, then all reads and nonce consumption occur in a single transaction. One failed grant rejects the entire batch, no partial results. Wrong signed scope or cursor, cross-device signatures, replay, expiry, revocation, STOP and TLS rotation are denied. The scoped payload mirrors the v0.7 exact read result: only a selected conversation's latest 20 messages, one selected task's status metadata, one selected activity event's metadata (no message body), or minimal transport status. A task status change can drive a locally user-approved phone notification, but no new activity-event IDs are implicitly granted. Actual Android push/background notification delivery is not supplied by this server.

## Resource and privacy bounds

- Single-read payload cap 128 KiB and batch response cap 512 KiB of compact UTF-8 JSON. On overflow return HTTP 413 after consuming the one-use nonce, without partial result or cursor. The phone should explicitly select fewer scopes; no hidden retry. A changed large session can be read via a suitably small sync batch if it fits.
- Phone TLS POST body cap remains 4 KiB; content length and exact body completion checked. A total 3-second body deadline rejects slow/incomplete uploads with 408 and closes the HTTP connection; compressed/encoded body, forwarded identity, origin, owner token, cookie, non-TLS peers and arbitrary endpoints remain denied.
- No background surveillance, continuous polling, remote commands, clipboard access, direct notification scraping, owner token distribution, or public network/firewall/ADB configuration.
- Clients should retain cursors/snapshots only in private foreground memory unless the owner explicitly enables secure storage. Notification content must be minimal and owner-approved; avoid rendering sensitive conversation text on lock screen. Revocation/STOP denies further reads but cannot recall a previously delivered approved snapshot.

## Acceptance

Tests run on actual pinned local TLS sockets with synthetic device keys and temporary app storage. They cover initial and subsequent unchanged sync, real local session/task mutation, unchanged selected activity metadata, deleted resource, exact scope and cursor isolation, cross-device and wrong signature, replay and concurrency, expiry/STOP/revoke, response overflow non-disclosure, 408 slow body and content-encoding denial. Physical Android, actual authorized ADB reverse, lock-screen notification rendering, Keystore hardware properties and background delivery remain unverified until a real device is connected and explicitly tested.
