# Private USB phone bridge (v0.7)

**Local TLS protocol implemented and tested using synthetic device keys. A physical Android device/USB ADB reverse is required for phone acceptance. No actual phone connection is implied.** Existing Ed25519 direct-loopback pairing remains separate, unchanged.

## Opt in and transport

Launch the existing service explicitly with `python -m local_agent --data-dir <private-data-dir> --phone-bridge`. This starts the ordinary owner service on its existing loopback address and a **separate** TLS-only service bound to IPv4 `127.0.0.1:18787`. Default launch does not start the phone service. There is no public IP binding, LAN listener, reverse proxy, account relay, firewall change, automatic ADB action, remote shell, keyboard injection, arbitrary tool/file access or fallback to plaintext. If the fixed port cannot bind, startup fails closed.

The TLS service creates a fresh self-signed ECDSA certificate with IP SAN `127.0.0.1`, validity 24 hours, TLS >=1.2, SHA-256 DER certificate pin. Only encrypted PKCS8 private-key material is temporarily written under the private data directory; the encrypted temporary files are removed as soon as SSLContext loads the identity. The in-memory certificate/key are ephemeral. Any full bridge restart creates a new pin and revokes prior device grants, requiring fresh owner pairing. No owner bearer token is sent to the phone. The client validates exact DER pin, certificate validity and localhost SAN **before transmitting enrollment or proof**. Never ignore trust/hostname failure.

The only supported physical transport is an owner-authorized USB ADB reverse, with a physically connected authorized Android device. Before proceeding, inspect `adb devices -l`, choose the **exact expected** authorized USB serial and ask the user to approve device/transport if not already granted. Then use `adb -s <serial> reverse tcp:18787 tcp:18787`; verify the mapping with `adb -s <serial> reverse --list`. Disconnect with `adb -s <serial> reverse --remove tcp:18787`. Do not configure wireless debugging, ADB TCP/IP mode, router forwarding or a public API. If no device is connected/authorized, stop; a local loopback test is not phone acceptance.

## Owner-only localhost routes

The existing owner API (not the phone TLS port) hosts:
- GET `/api/phone-owner/status`: enabled, active, fixed endpoint, certificate_sha256 and transport status. Disabled by default.
- POST `/api/phone-owner/offers`: `{label, public_key, fingerprint, scopes, confirm:true}`. The phone generates its own non-exportable Android Keystore P-256 key. Copy its raw X.509 SPKI DER public key as unpadded base64url (canonical 91-byte key), verify the displayed lowercase SHA-256 SPKI fingerprint directly against the phone screen, choose exact read grants and explicitly confirm. Never send owner token or private key.
- GET `/api/phone-owner/devices`; DELETE `/api/phone-owner/devices/{id}` revokes; DELETE `/api/phone-owner/offers/{id}` cancels a pending offer.

Approved scopes: `status.read` (minimal transport status); `session.read:<32hex-id>` (only one exact conversation, title and latest 20 messages); `job.read:<32hex-id>` (one existing local task's id, kind, status, timestamps, never task text/results); `notification.read:<32hex-id>` (one existing local activity event's id, kind, created_at, never message text or actual phone notifications). No broad list or wildcard; up to five explicit grants.

The returned whole JSON object is the pairing text/QR payload:

```json
{"protocol":"personal-agent-phone/v1","endpoint":"https://127.0.0.1:18787","certificate_sha256":"<64 lowercase hex pin>","offer_id":"<32 hex>","fingerprint":"<64 lowercase hex SPKI digest>","scopes":["status.read"],"expires_at":1234567890,"message":"<unpadded base64url of exact signed claims>"}
```

Transfer to the specific phone using a trusted local channel; render QR locally only, no external QR generation service. Offer expires at 120 seconds and is bound to that key, exact scopes, certificate pin, endpoint, offer ID and nonce. Verify all claims on the phone before signing the exact decoded bytes; use Android Keystore `SHA256withECDSA` producing DER signature, unpadded base64url. Do not store offers in logs or analytics. No private owner token is part of the JSON object.

## Device-only TLS routes

The original three routes are below. v0.8 adds only two signed exact-scope sync routes described in [PRIVATE_PHONE_SYNC.md](PRIVATE_PHONE_SYNC.md):
- POST `/api/phone/pair` with `{offer_id,signature}`: consumes offer atomically; returns public device_id, label, fingerprint, scopes, creation time, revoked false. A device_id is not a bearer token.
- POST `/api/phone/challenge` with `{device_id,operation}`: fresh signed-request message (claims protocol, kind=request, device_id, challenge_id, operation, expires, nonce, certificate_sha256), expires in 30 seconds. Android verifies the claims and signs exact decoded message with its key.
- POST `/api/phone/execute` with `{device_id,challenge_id,signature}`: atomically checks grant, pin identity, signature, expiration, emergency STOP and revocation, consumes challenge, and reads only the selected resource. No mutations or general tool invocation.

Proofs are one-use (including concurrent replay), bound to the exact device and operation, bounded pending count and expiry by wall time plus monotonic deadline. STOP atomically clears pending offers/challenges; resume cannot revive them. A fresh proof is necessary after resume. Revocation is durable and removes remaining challenges. Cross-origin/native auth/cookie/forwarded headers, unexpected host, non-loopback peers, non-TLS, arbitrary paths/methods, oversized bodies and non-JSON requests are rejected. Responses prevent caching; no access logs. No owner management route is exposed on the TLS socket.

## Acceptance evidence and remaining gates

Native tests use an actual Uvicorn TLS socket with a newly generated certificate, hostname validation, DER pin verification, independent synthetic P-256 key, enrollment and challenge/read, scope substitution and cross-device denial, replay, expiry, revocation, STOP/resume, cert rotation, plain HTTP rejection, owner-route denial and listener shutdown. The real Android Keystore/USB tunnel, camera QR handoff, client certificate-pinning behavior on physical hardware, phone acceptance, owner UI screenshot and any phone notification functionality require their own evidence. HTTPS TLS localhost USB transport is not an internet-connected PWA or public deployment.
