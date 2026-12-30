# Windows candidate acceptance
- Local Windows 10 system combined full regression: 227 cases, 218 pass, 9 platform skips, no failures/errors; exact log qa-evidence/v07-local-regression.txt.
- Actual Chrome dashboard integrated workflow, file versioning and paired synthetic client read/revoke passed. Actual scoped native screenshot, click, type, scroll, exclusive takeover/return and close passed.
- Separate builder uses SHA-verified portable v0.4 runtime only, Git-tracked source, frozen npm lock, per-file manifest and ZIP verification. New portable candidate uses 8777 and separate preview root; explicit phone bridge opt-in.
- Final assembled exact-source archive and package acceptance to be recorded after build. Stable v0.3.1 is running; no replacement, migration or production data access, no signed installer claim.

## Final portable acceptance
Exact source d095bb0a5e864d2e8fcd34affba86e1a35a460bf, archive 19,535,461 bytes, 812 entries, SHA256 fc64614901a1268c5dc33fc85261bb22ee5749528e81d3ddb9f7962669170d24. Checked exact per-entry manifest, verified archive/extracted separate folder and actual bundled Python acceptance PASS (dashboard, auth guard, isolated launcher, approved workflow, DOCX bytes, STOP/resume, synthetic only). Initial launch attempt selected outer extraction folder; corrected to actual inner preview path and passed. No signed MSI/EXE, no Tauri acceptance, no stable data touched. Package preview 8777, optional phone TLS 18787, existing stable 8765. [Hosted Windows CI succeeded](https://github.com/shandilyaa349-cmd/personal-agent-/actions/runs/52781637754).
