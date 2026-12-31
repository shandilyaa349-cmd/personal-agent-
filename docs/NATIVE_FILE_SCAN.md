# Exact native file scan and owner-scoped transfer (B07)

The public PDF/TXT registry remains untrusted and download-only. The new separate
owner-reviewed scan permits only exact registered bytes up to 256 KiB. It stages
one disposable file, pins the local directory and file against reparse/write
races, independently checks the SHA before/after, and runs the fixed installed
Windows Defender executable with native custom-file scan and no remediation
command. Neither antivirus system settings nor existing files are changed.
An explicit process exit-zero plus actual completed/no-threats response is
required. Other locales, unavailable or inconclusive scans fail closed. No
claim of guaranteed safety or that OS antivirus never consults cloud services.
A separate one-use 90-second scanned-download token returns exactly the scanned
bytes, with digest and attachment-only headers. STOP revokes outstanding approvals.
Unscanned legacy download remains explicitly unscanned and untrusted.

The new owner-selected transfer accepts a single local non-sensitive UTF-8 TXT
up to 64 KiB, an exact filename + digest and independent review. It runs the
same native scan, then posts actual multipart bytes only to a newly created
app-owned loopback receiver with random per-operation challenge. Receipt verifies
delivered bytes and receiver cleanup. No arbitrary path, public site upload,
input credential, durable uploaded bytes, or automatic remote destination.
The browser panel adds explicit review, approval and exact receipt controls.

## Actual evidence, Windows

- Actual RFC Editor public text (8,008 bytes), SHA-256
  b6869c8984701701bc2e6973b6ffc750d497f845cc1a65a106e9301590a13ab0.
- Actual W3C public dummy PDF (13,264 bytes), SHA-256
  3df79d34abbca99308e79cb94461c1893582604d68329a41fd4bec1885e6adb4.
- Both fetched over pinned HTTPS, native Defender completed and reported no
  threats (actual scanner PIDs and return code verified), exact scanned-download
  SHA readback passed. No external content opened or rendered.
- Actual disposable owner-selected TXT scanned then transferred through real
  multipart loopback receiver with independent receipt and cleanup. Replay,
  wrong scope, arbitrary destinations, non-text/private names, sensitive input,
  and STOP were denied. Unavailable scanner test issued no download token.
- Five new focused tests passed in 10.120s with real public and native opt-ins.
  Existing external regression 10 passed, one live opt-in skipped in separate
  11-test run. Integrated browser acceptance remains separate.

Scope-limited B07 acceptance proven for explicit public downloads and
owner-approved local TXT transfer. No arbitrary browser form upload, public
destination authorization, or vendor parity claim.
