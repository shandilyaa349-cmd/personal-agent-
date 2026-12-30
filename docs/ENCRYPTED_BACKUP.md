# v0.7 encrypted offline backup and selective reset

This is an opt-in local maintenance feature, not cloud synchronization, upstream account recovery, a forensic erase tool or a live reset endpoint. It does not execute restored tasks or automation. Do not use it while the official service is running.

## Create a verified encrypted backup

Stop only the owner-started local agent normally (close its launcher / Ctrl+C). Verify the process exited and its configured local port is no longer listening; the current runner's advisory lock additionally refuses a concurrent maintenance command. Do not stop an unrelated process. Use the exact registered app data directory, not the code folder.

Windows (same logged-in OS user, DPAPI CurrentUser):

```powershell
python -m local_agent.backup --data-dir "<managed app data>" create "<new external backup path>.paos" --mode dpapi
```

Windows/Linux passphrase mode (interactive hidden input, minimum 12 characters, confirmed twice, no command argument or environment secret):

```powershell
python -m local_agent.backup --data-dir "<managed app data>" create "<new external backup path>.paos" --mode passphrase
```

Both modes use AES-256-GCM authenticated encryption. Passphrase mode uses Scrypt with fresh salt; DPAPI wraps a fresh random AES key to the current Windows user. Keep the passphrase safely; DPAPI backups require the original Windows user context. No plaintext temporary backup, no provider API, no credential exports. A self-decrypt check and SHA-256 readback must pass. The backup path must be fresh and outside the root. The receipt binds the exact root, verified encrypted file and backed-up source fingerprint.

The sealed payload includes the **sanitized database and its matching memory encryption key together**, plus verified registered text workspace files, generated notes and registered artifacts. The owner bearer token is never included; exact copies found in backed-up file/DB content cause refusal. No credential vault, owner access token, device/phone authentication material, transport certificate keys, active leases, imported mail, or external credentials are restored. Projects and immutable registered workspace-revision lineage are included. Device-auth tables and executable triggers are removed from the in-memory snapshot; unused pages are vacuumed. The payload is intentionally not a byte-for-byte raw database replica. Unknown database schema, malformed key, missing/mismatched registered file, unregistered workspace/artifact file, linked path or size-limit violation refuses backup. Review the exclusions before a reset; this is not a guarantee against arbitrary unknown secrets typed by an owner into ordinary text.

## Restore only into a new disposable root

```powershell
python -m local_agent.backup --data-dir "<new empty disposable root>" restore "<backup path>.paos" "<exact SHA-256>" --mode dpapi
# Or use --mode passphrase for a passphrase-protected backup; prompt is hidden.
```

The CLI requires an explicit restore phrase. Authenticity and checksum are verified **before creating** the destination. Existing nonempty paths are refused. The restored root has a new owner token, STOP, disabled schedules/goals/specialists, cancelled pending tasks, no vault or device grants. Only fresh local owner authorization may enable new external tasks. Interrupted restore blocks runtime startup through a durable journal; an exact explicit recovery can discard that partial disposable root. The original backup stays intact. Recovery is local and cannot undo prior external calls, messages or forms.

## Full disposable reset (mandatory backup)

First create a verified encrypted backup as above. Then:

```powershell
python -m local_agent.maintenance --data-dir "<same disposable root>" preview-reset
python -m local_agent.maintenance --data-dir "<same disposable root>" confirm-reset
```

The preview and confirmation now refuse a missing, expired, modified or mismatched backup. Any backed-up source change requires a **new** backup; receipts expire for reset after 15 minutes. The existing one-time exact-root approval and DELETE DISPOSABLE WORKSPACE phrase remain required. A matching backup checksum is recorded in the durable reset journal. Recovery of an interrupted new reset still requires that exact backup file. Older incomplete reset journals without backup evidence require manual review; they are not silently replayed. Full reset remains restricted to explicitly initialized disposable roots.

## Selective disposable reset

```powershell
python -m local_agent.backup --data-dir "<same disposable root>" preview-selective memory
python -m local_agent.backup --data-dir "<same disposable root>" confirm-selective memory
```

Or substitute `conversations` for both commands. The exact scope, root, fresh backup checksum and challenge are bound and single-use. The confirm command requires the literal DELETE SELECTED DISPOSABLE DATA phrase. Memory scope removes global and project memory rows and locally recorded project fact versions (task logs may still contain their originating text). Conversations scope removes chat-session/messages and project-session links, detaches retained project memories from deleted source chats, removes entire project fact histories that contain a session-derived source (to avoid retained message quotes or reviving old values), preserves independent manual/document fact histories, and invalidates session-scoped local/phone device grants. Profile, workspace and unrelated records remain. It is logical deletion, not forensic removal; the encrypted backup itself intentionally preserves the prior selected data. Both scopes leave STOP active. Neither permits live/ordinary user-data deletion.

## Stable v0.3.1 upgrade barrier

Do **not** point this release at the currently installed v0.3.1 data directory or overwrite its installation. v0.3.1 predates the managed-root lock marker, so the current backup tool deliberately refuses that unregistered path. Before a separately approved migration, the owner must stop the existing launcher, confirm its exact process and listening port have ended, identify the correct data root, and authorize a separately staged migration/legacy compatibility audit. Do not fake a marker, run a newer engine against the original to manufacture one, or include raw token/vault files in a backup. Until a compatible offline migration is proven, preserve v0.3.1 unchanged and test v0.7 in a separate disposable root. This change did not back up, reset, stop, migrate or install anything against that live data directory.

## Evidence

Dedicated Windows tests cover actual DPAPI and passphrase encryption, authenticated restore with new token/STOP, retained memory/session/file contents, omission of auth/device/mail/vault material, exact owner token-copy refusal, mandatory backup/fingerprint/tamper refusal, selective two-step scope and replay rejection, busy/unmanaged/ordinary reset denial and interrupted restore recovery. The prior Windows maintenance suite remains enabled, now using real verified encrypted backups before full reset. No personal data or real external connector was used.
