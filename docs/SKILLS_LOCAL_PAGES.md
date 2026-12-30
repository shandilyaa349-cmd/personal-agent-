# Reviewed skill lifecycle and private versioned pages (v0.9 candidate)

## Declarative skill lifecycle

A reviewed custom skill is a bounded manifest of 1-3 allowed local workflow templates, not executable code or an imported script. Review the exact manifest and digest, then explicitly approve installation. New versions of an existing ID must increase the numeric semantic version; previous manifests are immutable. Prior versions are not automatically disabled.

- **Test exact skill (dry run):** validates selected enabled manifest, exact title/body and allowed commands using the real parser. Records the successful test count/time for that exact version; no input body or generated file is stored by the test itself.
- **Review workflow:** returns exact commands without executing. The existing workflow planner and owner approval gate remain mandatory for execution.
- **Disable/enable:** an expiring one-time review binds exact skill ID, version, digest, previous state, desired state and state revision. Replays, mismatches, STOP and state ABA changes invalidate stale review. Disabled versions cannot create fresh previews/tests; existing independently submitted workflows and completed artifacts are not undone.
- **Upgrade:** prepare the existing manifest as a new version in the editor, edit its permitted fields and submit a new exact review. Neither review nor install executes any workflow.

## Private local pages and trackers

Owner-authenticated local service routes support a bounded typed document: title, headings (level 2/3), paragraphs, checklists with actual completion status, rectangular text tables, and registered app-generated artifact references. All content is stored as encrypted immutable revisions; no executable markup, arbitrary file path, external link navigation, remote sharing or code execution.

Every create/save creates a revision. Edits must specify the exact current revision and stale edits are refused. Historical revisions are read-only. Explicit restore creates a new revision and preserves the original and intermediate versions. Comments are immutable local text and tied to an exact revision. Attachments reference registered local artifacts; the existing authenticated download route separately checks actual file integrity. The editor never accesses otherwise unregistered files.

The local page panel is available as `LocalPagesPanel`; the integrated dashboard attaches it in its files/workspace view. All displayed user text uses React text escaping, not HTML injection. The table editor stores text cells, not spreadsheet formulas. Existing conservative credential-like input rules apply. Maximum 40 pages, 30 revisions and 100 comments per page, 20 bounded blocks per revision. This is not a general word processor, collaborative page system or arbitrary external CMS.

## Backup and reset

Page revisions/comments and immutable skill status are retained in the encrypted local backup. Restored backups still start in STOP, with new owner token and no restored external authorization. Project document/chunk/fact schema is explicitly included in the backup allowlist. In a separately approved disposable selective reset, memory scope clears global/project memories and local project fact versions; conversations scope removes chat data, links and any fact history containing a message-derived source, retaining independent manual/document facts. Document indexes and source files remain independent. Ordinary/live data reset remains unsupported.

## Verified local evidence

Native Windows focused tests cover immutable version/import, monotonic update, exact state approval/ABA/STOP, persistent dry run, no tasks before existing workflow approval, exactly one approved note after retry, page type validation, registered attachment reference, owner auth, stale revision rejection, immutable history, comment persistence, explicit restore, STOP, encrypted backup restore and scoped fact history reset. A real owned localhost server process was started, used by HTTP to import/test a skill and create/edit/comment a local page, terminated, restarted and read back successfully. Only disposable synthetic data was used. Existing MCP regression also passed. The new UI passed the isolated TypeScript no-emit check; integrated browser interaction acceptance belongs to the final integration run.
