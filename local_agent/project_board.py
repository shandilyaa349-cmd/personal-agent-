"""Owner-reviewed project page snapshots and live goal metrics.

No project can link a page or goal already linked to a different project.
Pages are pinned to an exact immutable revision, and all attachment references
must already have an exact document index in this project. Board GET never
executes tasks, reads files, or retrieves external content.
"""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .engine import now
from .local_pages import PageDocument, _digest


MAX_LINKS = 80


class BoardLink(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["page", "goal"]
    resource_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int | None = Field(default=None, ge=1, le=30)
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    confirm: StrictBool

    @model_validator(mode="after")
    def exact(self):
        if self.kind == "page" and (self.revision is None or self.digest is None):
            raise ValueError("Exact page revision and digest required")
        if self.kind == "goal" and (self.revision is not None or self.digest is not None):
            raise ValueError("Goal links do not accept page revision fields")
        return self


class BoardUnlink(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: StrictBool


class ProjectBoard:
    def __init__(self, engine):
        self.engine = engine
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_board_resources(
                project_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('page','goal')),
                resource_id TEXT NOT NULL, revision INTEGER, digest TEXT, linked_at TEXT NOT NULL,
                PRIMARY KEY(kind,resource_id))""")

    def _project(self, c, pid):
        if c.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone() is None:
            raise HTTPException(404, "Project unavailable")

    def _mutating(self, c, pid, confirm):
        self._project(c, pid)
        if not confirm or self.engine._stopped(c):
            raise HTTPException(409, "Explicit confirmation required; emergency stop must be inactive")

    def _page(self, c, pid, rid, revision, digest):
        header = c.execute("SELECT current_revision FROM local_pages WHERE id=?", (rid,)).fetchone()
        row = c.execute("""SELECT document,digest FROM local_page_revisions
                         WHERE page_id=? AND revision=?""", (rid, revision)).fetchone()
        if not header or not row:
            raise HTTPException(404, "Page revision unavailable")
        try:
            data = json.loads(self.engine.dec(row["document"]))
            validated = PageDocument.model_validate(data).model_dump()
            if _digest(data) != digest or _digest(validated) != digest or row["digest"] != digest:
                raise ValueError("digest")
        except Exception:
            raise HTTPException(409, "Page digest does not match reviewed revision") from None
        for block in validated["blocks"]:
            if block["type"] != "attachment":
                continue
            # A project board cannot introduce an artifact from another project.
            aid = block["artifact_id"]
            own = c.execute("""SELECT 1 FROM project_documents d JOIN artifacts a
                      ON d.reference=a.id AND d.digest=a.digest
                      WHERE d.project_id=? AND d.kind='artifact' AND d.reference=?""", (pid, aid)).fetchone()
            other = c.execute("""SELECT 1 FROM project_documents WHERE project_id!=?
                      AND kind='artifact' AND reference=?""", (pid, aid)).fetchone()
            if not own or other:
                raise HTTPException(403, "Page attachment must be indexed in this project")
        check_items = [item for block in validated["blocks"] if block["type"] == "checklist" for item in block["items"]]
        return {"id": rid, "revision": revision, "digest": digest, "document": validated,
                "current_revision": header["current_revision"],
                "superseded": revision != header["current_revision"],
                "open_checklist_items": sum(not item["done"] for item in check_items),
                "completed_checklist_items": sum(item["done"] for item in check_items)}

    def _goal(self, c, rid):
        row = c.execute("SELECT * FROM goals WHERE id=?", (rid,)).fetchone()
        if not row:
            raise HTTPException(404, "Goal unavailable")
        counts = {x["status"]: x["n"] for x in c.execute("""SELECT t.status,COUNT(*) n
                  FROM goal_runs r JOIN tasks t ON r.run_id=t.id WHERE r.goal_id=? GROUP BY t.status""", (rid,))}
        milestones = []
        for m in c.execute("SELECT * FROM goal_milestones WHERE goal_id=? ORDER BY rowid", (rid,)):
            milestones.append({"id": m["id"], "title": self.engine.dec(m["title"]),
                "target_completed": m["target_completed"], "deadline_utc": m["deadline_utc"],
                "next_action": self.engine.dec(m["next_action"]), "achieved_at": m["achieved_at"],
                "achieved_run_id": m["achieved_run_id"],
                "progress_percent": min(100, round(100 * counts.get("completed", 0) / m["target_completed"])),
                "status": "achieved" if m["achieved_at"] else
                    "overdue" if m["deadline_utc"] and m["deadline_utc"] < now() else "in_progress"})
        return {"id": rid, "title": self.engine.dec(row["title"]), "enabled": bool(row["enabled"]),
                "next_due": row["next_due"], "run_states": counts, "milestones": milestones}

    def link(self, pid, body):
        with self.engine.tx() as c:
            self._mutating(c, pid, body.confirm)
            rid = body.resource_id
            old = c.execute("SELECT * FROM project_board_resources WHERE kind=? AND resource_id=?",
                            (body.kind, rid)).fetchone()
            if old and old["project_id"] != pid:
                raise HTTPException(409, "Resource already linked to another project")
            if not old and c.execute("SELECT COUNT(*) FROM project_board_resources WHERE project_id=?",
                                     (pid,)).fetchone()[0] >= MAX_LINKS:
                raise HTTPException(409, "Project board link limit reached")
            value = self._page(c, pid, rid, body.revision, body.digest) if body.kind == "page" else self._goal(c, rid)
            if old:
                # Owner may re-pin to a different exact immutable revision.
                c.execute("""UPDATE project_board_resources SET revision=?,digest=?,linked_at=?
                             WHERE project_id=? AND kind=? AND resource_id=?""",
                          (body.revision, body.digest, now(), pid, body.kind, rid))
            else:
                c.execute("INSERT INTO project_board_resources VALUES(?,?,?,?,?,?)",
                          (pid, body.kind, rid, body.revision, body.digest, now()))
            return {"linked": True, "kind": body.kind, "resource": value, "executed": False}

    def unlink(self, pid, kind, rid, confirm):
        with self.engine.tx() as c:
            self._mutating(c, pid, confirm)
            if not c.execute("DELETE FROM project_board_resources WHERE project_id=? AND kind=? AND resource_id=?",
                             (pid, kind, rid)).rowcount:
                raise HTTPException(404, "Project board link unavailable")
            return {"unlinked": True, "source_preserved": True, "executed": False}

    def listing(self, pid):
        with self.engine.tx() as c:
            self._project(c, pid)
            pages, goals = [], []
            for row in c.execute("SELECT * FROM project_board_resources WHERE project_id=? ORDER BY linked_at,resource_id", (pid,)):
                try:
                    if row["kind"] == "page":
                        value = self._page(c, pid, row["resource_id"], row["revision"], row["digest"])
                    else:
                        value = self._goal(c, row["resource_id"])
                    value["source_state"] = "linked"
                except HTTPException:
                    # Do not leak title/content if attachment ownership changed.
                    value = {"id": row["resource_id"], "source_state": "unavailable"}
                value["linked_at"] = row["linked_at"]
                (pages if row["kind"] == "page" else goals).append(value)
            documents = [dict(row) for row in c.execute("""SELECT id,kind,path,revision,digest,format,chunk_count,indexed_at
                          FROM project_documents WHERE project_id=? ORDER BY indexed_at,id""", (pid,))]
            for doc in documents:
                # Index metadata only; existing retrieval/preview re-verifies bytes.
                doc["source_state"] = "index_metadata_only"
            decisions = c.execute("""SELECT COUNT(DISTINCT fact_id) FROM project_fact_versions
                                  WHERE project_id=?""", (pid,)).fetchone()[0]
            return {"project_id": pid, "scope": "project_only", "pages": pages, "goals": goals,
                    "documents": documents, "decision_lineages": decisions, "executed": False}


def install_project_board(app, engine, auth):
    board = ProjectBoard(engine)
    router = APIRouter(prefix="/api/projects/{pid}/board", dependencies=[Depends(auth)])

    @router.get("")
    def get_board(pid: str):
        return board.listing(pid)

    @router.post("/link")
    def link(pid: str, body: BoardLink):
        return board.link(pid, body)

    @router.post("/{kind}/{rid}/unlink")
    def unlink(pid: str, kind: Literal["page", "goal"], rid: str, body: BoardUnlink):
        return board.unlink(pid, kind, rid, body.confirm)

    app.include_router(router)
