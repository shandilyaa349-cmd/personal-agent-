# Reset and recovery — safe disposable workspace gate

The offline maintenance CLI uses the official loopback runner's OS advisory-lock guard. It refuses an ordinary/live root, unknown path or files, active service or vault writer, linked file, recorded active work or specialist run lease. Service crash releases lock; interrupted confirmed reset writes a journal which blocks official service startup until explicit recovery. Only an empty directory explicitly initialized as disposable may be reset. No production user files have been reset.

## Export first
```powershell
python -m local_agent.maintenance --data-dir "<registered app data root>" export-workspace "<new export outside app root>.json"
```
Export only registered digest-verified text; no database, chat keys/token, device private keys, credential vault, imported mail, unregistered files, or executable content. Credential-like text is conservatively filtered, not a guarantee against every type of secret. Review before sharing. No automatic import/restore.

## Confirm only a disposable owned test workspace
```powershell
python -m local_agent.maintenance --data-dir "<new empty disposable test directory>" init-disposable
python -m local_agent --data-dir "<same disposable test directory>" --port 18779
# Stop this test backend, not the existing installed app.
python -m local_agent.maintenance --data-dir "<same disposable test directory>" preview-reset
python -m local_agent.maintenance --data-dir "<same disposable test directory>" confirm-reset
```
The last operation requires interactive confirmation of exact workspace ID, one-time challenge and DELETE DISPOSABLE WORKSPACE. The challenge expires; wrong root/replay/unknown entries fail. Safe schedule cancellation and local grant/lease invalidation occur only when no active work is found. Fresh database and token boot in STOP mode; previous token HTTP401 and new authorized token HTTP200 were verified with real local process restart. Pending vault grant challenges rejected after reset. Reset cannot undo already dispatched external actions or provider-side token permissions. Filesystem deletion is not forensic erasure.

## Interrupted reset
Use recovery-status and recover-reset with the same exact root and recorded ID/explicit phrase; it finishes only an already-confirmed disposable cleanup. Never clear an unknown live lock or force-delete arbitrary paths. See docs/WORKSPACE_MAINTENANCE.md for commands and exact limits.

## Evidence
Windows registered export, wrong root/expiry/replay, ordinary/root active refusal, hardlink/tamper/unknown-file denial, native DPAPI local grant removal, runtime process forced termination and lock release, actual reset then restart old token rejected, fresh STOP, and persisted specialist lease refusal tested. Full production user-data reset and full backup restore remain blocked deliberately.
