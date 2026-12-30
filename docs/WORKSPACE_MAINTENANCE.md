# Offline workspace maintenance (v0.6 development)

This is a deliberately narrow **offline-only** maintenance CLI, not production account reset or backup restore. Stop the official local service first. It uses an OS advisory lock that is automatically released if the owning process exits, including forced termination. Do not run multiple local servers against one data directory or bypass the official `python -m local_agent` runner.

## Export a managed workspace

```powershell
python -m local_agent.maintenance --data-dir "<registered app data root>" export-workspace "<new export path outside root>.json"
```

The export is limited to registered, digest-verified text files in the app-owned workspace. It never includes the database, local access token, encryption key, credential vault, imported mail, notes, generated artifacts, device keys, or unregistered files. Credential-like content is omitted conservatively. Unknown secret formats cannot be guaranteed detectable; review exported text before sharing. It is not a full backup and has no automatic restore/execution. Publication is atomic and refuses an existing output path.

## Reset a disposable test workspace only

As of v0.7, both preview and confirmation require a fresh encrypted backup, verified checksum and unchanged source fingerprint. Follow [Encrypted backup](ENCRYPTED_BACKUP.md) before either reset command.

Ordinary user or live data directories cannot be converted to disposable roots and are expressly refused. A reset cannot undo external calls, sends, submitted forms or upstream credentials; local grant removal is not provider-side token revocation. Reset is irreversible (file deletion is not guaranteed forensic disk erasure).

```powershell
python -m local_agent.maintenance --data-dir "<new empty disposable directory>" init-disposable
python -m local_agent --data-dir "<same disposable directory>" --port 18779
# Stop the owned test server. Then:
python -m local_agent.maintenance --data-dir "<same disposable directory>" preview-reset
python -m local_agent.maintenance --data-dir "<same disposable directory>" confirm-reset
```

The last command prompts in an interactive terminal for the exact workspace ID and short-lived one-time challenge and the literal phrase DELETE DISPOSABLE WORKSPACE. A different root, expired/replayed challenge, unknown workspace entry, linked path, active service, vault writer or recorded in-flight action or specialist lease refuses reset. The approved journal survives interruptions. Pending scheduling/device approvals and local connector grants are canceled/removed, prior vault challenge epochs fail after reset, and fresh tokens/data start in STOP state. Resume only explicitly.

```powershell
python -m local_agent.maintenance --data-dir "<same disposable directory>" recovery-status
python -m local_agent.maintenance --data-dir "<same disposable directory>" recover-reset
```

Interrupted confirmed resets block official service startup. Recovery requires the matching root and recorded reset ID and explicit phrase, and only completes that already-authorized cleanup. It does not replay external operations.

## Windows verification

Actual isolated Windows tests include registered export, exact approval, expiry/replay denial, ordinary/live/active root refusal, unknown-entry denial, durable fault-injected recovery, revoked local DPAPI grant and pending challenge, old token denial and fresh STOP. The native process test starts a real loopback service at an ephemeral port, verifies busy maintenance denial, terminates only that owned process, resets the disposable root, restarts the service and verifies old token HTTP 401, new token HTTP 200 and STOP. No real user data, external account, communication, action or installed service touched.

Integrated v0.6 LIVE-05 additionally verified the actual public GitHub/IANA reads, local real DPAPI synthetic grant revocation before any credential-backed call, registered text export and disposable reset with old owner token denied and fresh STOP. Actual authenticated external account is still unavailable.
