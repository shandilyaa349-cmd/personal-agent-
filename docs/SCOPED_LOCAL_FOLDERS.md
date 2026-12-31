# Explicit local Windows folder tools (C01)

The owner can select a specific nested local directory, choose read, write,
non-recursive filename search and/or organize rights, and explicitly approve a
15-minute in-memory grant. Each operation is independently previewed and requires
a 60-second one-use execution confirmation. Neither the model nor automated tools
receive a folder capability, path or file contents.

The scope is Windows fixed/removable drives only; no drive root, whole profile,
system folders, UNC, private credential/session paths, ADS, traversal,
executable file extensions, or arbitrary shell. Files are limited to 256 KiB
non-sensitive UTF-8 TXT/MD/CSV/JSON. A deliberately conservative sensitive-text
filter can reject legitimate numeric strings; it is not an exhaustive DLP model.
Search is one directory at a time, capped at 100 actual entries; no recursive
walk and no content reads from search. Every root and destination ancestor
is pinned with native non-delete-sharing handles, reparse points rejected,
and exact root volume/file identity checked. File reads and moves recheck
native identity, single-link state and the reviewed SHA-256. Writes use a
new same-directory staging file, verify actual written bytes after flushing,
and publish with handle-bound native no-replace rename. Existing paths are
never overwritten. A hard crash may leave an unpublished random stage file;
cleanup is not claimed after OS/process loss.

CLI: from the candidate directory, run
`runtime\python.exe -m local_agent.scoped_files_cli`.
The CLI is operator-interactive, with exact grant and execute confirmations.

Integration: call `install_scoped_files(app,engine,auth)` from
`local_agent.scoped_files_api` and retain the service. Revoke the service in
emergency STOP and lifespan shutdown; no grant survives restart. Mount
`<ScopedFilesPanel token={token} request={request} stopped={stopped}/>` in Files
or Settings. The browser never automatically uploads or opens a local file;
it shows exact scope and operation review.

## Actual local acceptance

Six tests passed on Windows in 0.428 seconds, using only disposable synthetic
directories. Actual Win32 write/readback, read, bounded filename search,
handle-bound rename, and owner-authenticated API calls; real hardlink and
junction denial; traversal, root substitution, stale receipt, no-overwrite races
and staging cleanup; denied private path, non-text, sensitive text, unsupported
rights, no confirmation, replay and STOP/revoke. No user files accessed, no
network, no actual external side effect. UI source added; integrated browser
acceptance remains separate. Non-Windows is explicitly unavailable, not simulated.

C01: new owner-scoped Windows directory read/write/search/organize implemented
and actual native acceptance proven for the bounded text formats above.
No arbitrary filesystem access, background scans, destructive overwrite/delete,
or binary/executable file handling; no claim of unrestricted vendor parity.
