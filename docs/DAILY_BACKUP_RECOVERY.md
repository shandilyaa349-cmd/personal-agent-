# Production guide gap: local daily backups and tested recovery

Source: user-provided "Production-Grade Software with AI Agents" (BrightPitch / Ayush Kulkarni), pages 5 (schedule database backups and test restore), 6 (idempotence for retried queue deliveries), and 12 (production checklist backup + tested restore). For this local-only SQLite application, an external Postgres/R2/GitHub secret is unnecessary. Adapt the intent to the existing encrypted offline workspace backup instead of introducing cloud storage or changing the database.

Baseline ece17cadeef2c27838ac6acd7e7184780bbffb84 already provided manually invoked encrypted backups, exact checksum restore to a new disposable STOP root, and extensive restore tests, but had no day-keyed schedule-ready backup command. The added feature is deliberately schedule-ready; no operating system task or live user-data backup was created during implementation/acceptance.

## Owner usage and scheduling

Choose a dedicated **existing, ordinary folder outside the managed workspace**, preferably on a separately protected local disk. Start the command using the same user account and exact existing app data directory. Do not use a shared/public folder.

    python -m local_agent.backup --data-dir /exact/managed-root daily /exact/backup-folder --mode dpapi

On Windows, configure Task Scheduler to run the existing app's authorized Python runtime/command under the same logged-in owner, once per day after the planned app shutdown, with retry on nonzero exit and no concurrent task instance. DPAPI binds decryptability to the current user; do not run as SYSTEM or export secrets in task arguments. The active app is never stopped by this command. If it holds its existing workspace lock, the backup refuses with nonzero exit; the scheduler may retry later. A machine that remains offline or app that never closes cannot claim a successful scheduled backup.

Cross-platform owner-invoked alternative: choose --mode passphrase, which requires interactive hidden passphrase entry. No unattended passphrase storage or cloud API is introduced. This is not an automated backup option without a human entering the passphrase.

Every first successful UTC-day run publishes a new encrypted file named paos-<root-id>-<YYYY-MM-DD>.paos. Same-day repeats authenticate and decode the actual on-disk backup; they return already_verified with the same digest, even if the source changed afterward. For an additional same-day fresh copy use the original manual create command. Retention is bounded at 14 matching daily files per root in the selected folder; no previous file is ever automatically deleted, replaced, or moved. At the cap the command refuses new copies until the owner reviews and archives old snapshots. It also bounds the dedicated directory scan.

## Security and recovery

The schedule day is authenticated as AES-GCM associated data. A yesterday copy, different-source file, tampered date, wrong passphrase, invalid database/file manifest, linked path, or mutation during readback cannot satisfy a daily retry. Original manual backup schema without a schedule day remains readable by this implementation. The new optional schedule-day header requires the updated implementation when restoring daily copies.

The existing offline guard, encrypted payload and sanitized backup content remain in force. Daily copies exclude owner bearer, connector credentials, device authentication, imported mail and active leases. Publication is existing exclusive atomic no-overwrite behavior; the exact content is independently decoded/validated and read back. No daily backup issues or alters the manual reset-approval receipt; user must still create a fresh manual backup before any existing reset workflow.

Restore only to a separate new disposable directory using the existing restore command with the exact returned SHA256 and explicit owner approval. A restore opens STOP with a fresh token, verifies SQLite data and registered file integrity, cancels old approved/pending work, and does not reopen external accounts or restore device credentials.

## Native acceptance (Windows)

New actual tests: four cases passed with real encrypted backup files, including two-day passphrase snapshots, same-day idempotence after Engine reopening and source changes, restored application startup and SQLite integrity_check, memory/chat/file contents, actual DOCX download/readback, cancellation of an approved objective without extra note, real current-user DPAPI noninteractive CLI repeated invocation and restore, wrong password, copied day/root rejection, tampered authenticated header, change-after-readback fault injection, busy app lock, bounded retention without deletion, and manual reset receipt preservation.

The first broader test run's synthetic fixture had an incorrectly escaped newline in a document request; corrected fixture and reran, with no production safeguard weakened. Final exact test run: 15/15 passed in 26.852 seconds, no failures or skips (new daily tests, existing backup tests, conversation backup extras). All tests used fresh disposable synthetic roots; no real user workspace or system scheduler was modified.
