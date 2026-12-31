# Signed local event triggers (D06)

This feature accepts a direct loopback POST from a deliberately configured local sender. It never opens a new listener, public port, LAN route or remote proxy. On receipt it creates exactly one encrypted local notification (in Scheduled suggestions) and one encrypted activity receipt. It cannot run commands, start browser/computer control, send messages, invoke models or access account data. The caller supplies only a fixed event type, Unix timestamp and random nonce; the notification text is determined by the owner at grant review, not by the caller.

## Owner setup

1. Approve an exact notification through the authenticated local API: POST /api/signed-events/preview with a title, event type (job_ready, file_ready or status_changed), suggestion, and ttl_seconds (60–3600).
2. Review the exact returned scope and POST /api/signed-events/reviews/{review_id}/approve with {"confirm":true}. The one-time response contains a random 256-bit signing key. Treat it as sensitive; do not paste it into chat, Git, a generated artifact or model prompts. Keep it only in the intended trusted local sender's secret memory/store.
3. GET /api/signed-events/grants lists metadata, never keys. DELETE /api/signed-events/grants/{grant_id}?confirm=true revokes it.

A grant is not transferable to another destination and cannot authorize owner API access. It expires at its configured TTL or process exit, and STOP revokes it, including across immediate resume. It permits at most sixteen deliveries, at least ten seconds apart. A fresh review is required for every new grant. Accepted nonces remain in memory until expiry; restarting makes every old key invalid. The audit and notification survive restart in the existing encrypted event/suggestion tables; no key is persisted there. Do not expose the local service through a proxy or port forward.

## Trusted sender protocol

The JSON body must contain exactly event, timestamp (integer UTC Unix seconds), and nonce (32 lowercase hexadecimal characters, unique per event). Maximum body 384 bytes; uncompressed application/json only. Sign the exact UTF-8 bytes with HMAC-SHA256 using the once-issued hex key. Signature message is:

personal-agent-signed-event/v1 + newline + POST + newline + /api/signed-events/intake/{grant_id} + newline + raw_body

Send the lowercase hex HMAC in X-Personal-Agent-Signature. The helper local_agent.signed_events.sign_event performs the calculation, with no network or credential storage. Timestamps outside +/-60 seconds, reused nonce, wrong event type, changed bytes, cross-grant signature, malformed or oversized input, browser Origin and forwarded proxy headers are denied. Use a trusted local HTTP client that does not proxy loopback.

## Integration

Mount install_signed_events(app, engine, auth) in create_app before the static dashboard, retaining its returned service. Include service.stop() in emergency STOP and service shutdown cleanup. SessionStore's existing local_review_epoch transaction also independently invalidates grants after any STOP, even if the caller immediately resumes.

## Evidence

Actual localhost TCP acceptance (no live external account): 4 tests passed including concurrent exactly-one notification/receipt, invalid signature and payload denial, freshness, size, rate limiting, replay, expiry, owner-only review and revocation, STOP/resume, process restart preserving encrypted notifications while rejecting old keys. This is a scoped local incoming event mechanism; external provider webhooks and public listening are intentionally unsupported.
