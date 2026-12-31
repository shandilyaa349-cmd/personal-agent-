# Owner-reviewed offline portability and explicit retention

Stop the local agent and close its server before running the CLI. A real
registered workspace lock is required. The dashboard only displays/copies
instructions; it never launches a maintenance command.

From the extracted candidate, use the bundled interpreter:

- `runtime\python.exe -m local_agent.portable_review --data-dir "<EXACT WORKSPACE>" export "<NEW BACKUP.paos>" --mode passphrase`
- `runtime\python.exe -m local_agent.portable_review --data-dir "<NEW UNUSED DISPOSABLE FOLDER>" import "<BACKUP.paos>" "<EXACT SHA256>" --mode passphrase`
- `runtime\python.exe -m local_agent.portable_review --data-dir "<EXACT WORKSPACE>" retention disabled_memory 30`
- `runtime\python.exe -m local_agent.portable_review --data-dir "<EXACT WORKSPACE>" retention dismissed_notifications 30`

Choose exact root/destination paths; existing output/restore targets are never
overwritten. Passphrases are entered only through the existing hidden local
terminal prompt. Windows DPAPI mode is optional for same-user backup, whereas
portable passphrase mode permits cross-device restore. No cloud service.

Export preview verifies the existing source fingerprint and registered backup
scope but creates no file. Confirmation rechecks the exact reviewed fingerprint
and destination, encrypts through the existing vetted backup implementation,
and verifies decrypted snapshot and output SHA before recording a fresh receipt.
Import preview verifies the exact source SHA, authenticates encrypted contents,
validates bounded file/database registry and reviews the new destination without
creating it. Separate one-use approval restores only into a new disposable root,
rotates owner authorization, stops execution and excludes owner tokens,
credential vault, device authentication, imported mail and active leases.
One-use 300-second review lives only in the interactive process.

Retention is independently opt-in, one scope and owner-chosen age (1-3650 days),
no automatic schedule. A dry run reads exact eligible IDs, timestamps,
ciphertext-row digest and memory revision but no plaintext content. Scope
supports old disabled global memory, or old dismissed notifications with no
active browser claim. Other memory, active/recent notifications and unrelated
history remain. Ordinary roots get no apply challenge. A separately registered
disposable root needs a fresh verified backup; apply rechecks backup
fingerprint and exact record set, consumes review, deletes only exact rows
transactionally and leaves the root stopped. This is logical selected-record
deletion, not secure erasure: task/event history, cached copies, prior backups
and other scopes are explicitly retained. Existing notification scheduler
retention policy is separate.

## Actual Windows acceptance

Five new tests passed in 5.953 seconds, with only synthetic disposable roots:

- Actual encrypted export and exact file readback, restored local database,
  registered file and conversation title, rotated owner token, device/vault/mail
  exclusions, stopped restore and one-use rejection.
- Actual source fingerprint mutation, backup SHA mismatch and occupied destination
  denial; no output or overwrite.
- Actual dry-run, logical age-selected disabled memory deletion (old enabled and
  recent disabled preserved), exact revision, restored prior backup containing
  all three memory records; no plaintext review disclosure.
- Actual dismissed notification + associated notification-state deletion only;
  active, recent and claimed records and other memory preserved. Ordinary root
  preview is read-only; active runtime lock denies preview and no apply challenge
  or deletion occurred.
- Actual changed reviewed revision/backup and review expiry rejection; no deletion.

No live user-data deletion, external writes, or automated schedule performed.
Full production root replacement and live ordinary-root retention deletion remain
deliberately unavailable; desktop UI only gives offline commands.
