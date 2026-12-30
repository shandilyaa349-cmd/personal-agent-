# Device pairing foundation (v0.4)

**Status:** locally testable pairing protocol, not a shipped phone connection. No public listener, relay, LAN bind, firewall rule, remote agent access, or third-party subscription is installed by this feature. The ordinary service remains bound to `127.0.0.1`; the launcher disables proxy header trust.

## Boundary

Owner management requires the existing local owner bearer token and same-origin/direct-loopback checks. Device management does **not** use that token. The device has its own Ed25519 key pair; only the raw 32-byte public key is supplied to the owner. The owner must independently verify the displayed SHA-256 key fingerprint on the device, choose exact grants, and issue an offer. An owner-approved offer expires in 120 seconds, is bound to that particular key, label and exact scopes, and can be cancelled. Only the matching private key can sign it. The service never returns a bearer or sends the private key to any server.

Permitted grants:

- `status.read`: read minimal loopback transport status.
- `session.read:<32-hex-session-id>`: read the title and latest 20 messages of one explicitly selected session. This is sensitive, opt-in data access; there is no session listing, wildcard, filesystem, shell, tool, task, connector, email, or write grant.

Each read requires a fresh short-lived challenge (30 seconds) bound to the exact device and operation. Signing a different device/operation does not authorize the request. The service atomically checks the active grant, verifies the Ed25519 proof, consumes the challenge, and reads that resource. Offers and challenges do not survive service restart; enrolled public-key grants do. Owner revocation clears outstanding device challenges immediately; emergency stop atomically clears all pending device proofs/offers and blocks device operation and enrollment while active, with owner revocation still available. Re-enrollment requires a fresh owner-authenticated offer. No default device is enrolled.

## API (same-origin direct localhost only)

1. The client generates an Ed25519 key pair using a secure local keystore or non-exportable WebCrypto key (client implementation not included here). Use the unpadded URL-safe base64 encoding of the raw 32-byte public key.
2. The local owner calls POST `/api/pairing/offers` with `{"label":"My device","public_key":"...","scopes":["status.read"]}`. Compare the returned fingerprint against the device, do not blindly grant unknown key material.
3. Transfer the returned offer to the device over a **trusted local channel**. The device checks the exact claims including the selected scopes, decodes the returned message (unpadded URL-safe base64), and signs those exact bytes. POST `/api/device/pair` with offer_id and signature (unpadded URL-safe base64 raw 64 bytes). The public device_id is not a token.
4. POST `/api/device/challenge` with device_id and an exact allowed operation. Verify the challenge claims locally; sign the decoded message. POST `/api/device/execute` with device_id, challenge_id, signature. A second execution of the same proof is denied.
5. Owner GET `/api/pairing/devices`; DELETE `/api/pairing/devices/{id}` revokes a device; DELETE `/api/pairing/offers/{id}` cancels a pending offer.

Do not put private keys, owner tokens, or signed proofs in logs, URLs, analytics, service-worker caches, localStorage, shared clipboard history, or external connectors. Device metadata contains only the label (encrypted in the existing local DB), public keys, scope names and times. Private device keys remain on the device. Device read responses set `Cache-Control: no-store`.

## Future phone transport gate

This implementation deliberately rejects non-loopback peer addresses, unexpected Host, cross-origin browser requests and forwarded identity headers. It is **not** an HTTPS pairing gateway and must not be exposed via port forwarding or public reverse proxy. Before remote access is enabled, add and independently test an authenticated private tunnel that terminates at the loopback service, server identity verification/TLS, peer verification, secure device key storage on the actual PWA/native client, an unmistakable owner pairing UI with fingerprint verification, user presence, revocation UX, and a tested mobile device connection. The same signed grant must remain authoritative, not the tunnel identity alone. The local owner token must never be transmitted to the phone.

Until those gates pass, this is a local foundation; actual Android/PWA-phone pairing, remote reachability, secure client key generation/enrollment UI and physical-device acceptance remain unimplemented/unverified. Do not label remote pairing as production ready.
