# Project board: exact page snapshots, milestones, and documents

From a selected project, **Project board** links an existing owner-local page
or goal. Both are explicit associations, not execution requests. A page link
includes its exact immutable revision and SHA-256; a goal link identifies the
exact existing goal. A given page or goal can belong to at most one project
at a time. A resource may be unlinked after confirmation without deleting
its underlying record or changing a goal's approval/schedule.

Pages stay pinned to the reviewed revision when their source is edited.
Select the current page again and confirm its new digest to update the pin.
All page attachment references must already have a matching registered
document index in the selected project. If index ownership changes, the
board withholds the referenced page's contents until the scope is resolved.
The global owner pages editor remains a single-owner interface; the board
is a project organization boundary, not multi-user authorization.

The board shows real persisted goal run state and milestone achievement,
checklist completion, current project decision lineage counts, and registered
document index metadata. Displayed document metadata is not fresh verification
of bytes (the existing project retrieval/preview flow performs that check).
The board never executes page instructions, schedules goals or retrieves external
sources. Existing standalone controls remain responsible for goal approval,
document indexing and page editing.

Owner-only API:
- GET /api/projects/{project_id}/board
- POST /api/projects/{project_id}/board/link (explicit confirm; page revision + digest)
- POST /api/projects/{project_id}/board/{kind}/{resource_id}/unlink (explicit confirm)

Encrypted backup preserves these local associations and the underlying
registered data. The restore process still starts stopped and never replays
the completed goal or activates connector grants.

Acceptance: real local page revision and checklist state, exact digest, actual
generated DOCX index, actual approved goal note and completed milestone, project
scope denial, unavailable attachment redaction, process recreation over the
same database, and encrypted backup/restore tests passed. UI type-check passed;
headed browser interaction is a separate acceptance pending shared integration.
