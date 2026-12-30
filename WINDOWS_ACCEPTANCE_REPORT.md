# Windows candidate acceptance
- Local Windows 10 system combined full regression: 227 cases, 218 pass, 9 platform skips, no failures/errors; exact log qa-evidence/v07-local-regression.txt.
- Actual Chrome dashboard integrated workflow, file versioning and paired synthetic client read/revoke passed. Actual scoped native screenshot, click, type, scroll, exclusive takeover/return and close passed.
- Separate builder uses SHA-verified portable v0.4 runtime only, Git-tracked source, frozen npm lock, per-file manifest and ZIP verification. New portable candidate uses 8777 and separate preview root; explicit phone bridge opt-in.
- Final assembled exact-source archive and package acceptance to be recorded after build. Stable v0.3.1 is running; no replacement, migration or production data access, no signed installer claim.
