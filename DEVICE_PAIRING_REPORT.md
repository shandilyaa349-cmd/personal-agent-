# v0.8 private transport
Exact implementation 2ccfb2dabdd64dfba15db8920f6c663286617ddc, integrated 58ffc43. Real TLS pinning and P-256 enrollment retained. New signed sync/challenge + execute accepts 1–5 exact pregranted read scopes, sorted canon, per-device/per-pin/per-resource HMAC cursors, changed/unchanged/deleted results, atomic consume/read and 512KiB cap, single read 128KiB, total 3s body deadline. Real 11/11 TLS focused tests, new 5 delta tests; source full 203 run, 193 pass, 10 platform skips, 0 failures. Replay/tamper/cross-device, expiry/STOP/revocation, no partial oversized result, no broad enumeration. Actual Windows TLS header-only close issue fixed and retested. Android source selected foreground, no real device or USB reverse; no public/LAN owner port, owner token never leaves laptop. See docs/PRIVATE_PHONE_SYNC.md.


## Expanded v1.2 native and autonomous acceptance

Actual local owner session expiry/revocation and previous host TLS regression passed; independent physical Android connection remains unavailable, no bypass or public API exposure. No unrestricted remote desktop.
