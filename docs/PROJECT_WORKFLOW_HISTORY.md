# Project workflow version history

Project templates use the existing bounded local note, document, unsent email
draft and reminder workflow planner. New template creation, revision and
disablement preserve authenticated immutable snapshots in encrypted local
storage. The **Inspect version history** action shows actual previous versions,
their step lists, state, provenance and integrity digest. History reads and
execution require the exact project scope.

Queuing a current enabled template creates the existing ordinary task approval.
It records the exact version and step snapshot; revising the template cannot
alter a queued task. Historical snapshots are read-only evidence and do not
grant execution permission. All versions are verified against the current
row on mutation/queue and archived versions are checked when inspected.
A tampered digest or a current row that no longer matches its snapshot is
rejected rather than silently replayed.

Older workspaces used a mutable template row. Migration records that actual
current row as `legacy_current`. It explicitly marks earlier unavailable
versions instead of inventing history. History is capped at fifty records per
template, with the final record reserved for disablement.

The owner-only endpoint is GET
/api/projects/{project_id}/templates/{template_id}/versions.
Encrypted backup/restore preserves exact versions without replaying active
tasks. The new workspace still starts stopped.

Actual tested: creation/revision/disable history, exact old-version task output
after a concurrent revision, current and cross-project scope denial, restart,
encrypted backup restore, legacy migration, tampered current/title and digest
rejection, and the final safety disable slot. TypeScript passed. Arbitrary
generated code and general toolbox skills remain outside this local workflow.
