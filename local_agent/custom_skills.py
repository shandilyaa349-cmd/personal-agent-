"""Reviewed custom skills: immutable local declarative manifests, no executable content."""
from __future__ import annotations

import hashlib
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from .engine import safe_text, commands_from_text, plan

SKILL_SCOPE = "local:declarative-skill.import"
MAX_CUSTOM_SKILLS = 30


class SkillManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    skill_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,39}$")
    version: str = Field(pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    steps: list[Literal["note", "document", "email_draft", "review_reminder"]] = Field(min_length=1, max_length=3)

    @field_validator("title", "description")
    @classmethod
    def text_only(cls, value):
        text = safe_text(value)
        if not text.strip() or any(ch in text for ch in "\r\n\t"):
            raise ValueError("Single line reviewed text required")
        return text


class SkillImport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    manifest: SkillManifest
    approval_id: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: StrictBool


class SkillValues(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=700)


def _hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _steps(manifest, values):
    title = safe_text(values.title)
    body = safe_text(values.body)
    if not title.strip() or not body.strip() or any(ch in title for ch in "\r\n\t"):
        raise ValueError("Invalid skill input")
    commands = []
    for step in manifest["steps"]:
        if step == "note":
            commands.append("note: " + title + "\n" + body)
        elif step == "document":
            commands.append("document: " + title + "\n" + body)
        elif step == "email_draft":
            commands.append("email draft: " + title + "\n" + body)
        elif step == "review_reminder":
            commands.append("remind me in 1 minute: Review " + title)
        else:
            raise ValueError("Unknown reviewed step")
    allowed = {"note", "document", "email_draft", "reminder"}
    for text in commands:
        parts = commands_from_text(text)
        if len(parts) != 1 or plan(parts[0])[0] not in allowed:
            raise ValueError("Custom skill may not introduce other actions")
    return [{"text": text, "kind": plan(text)[0]} for text in commands]


def install_custom_skills(app, engine, owner_auth, review):
    with engine.tx() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS custom_skill_manifests(
            skill_id TEXT NOT NULL, version TEXT NOT NULL, manifest BLOB NOT NULL,
            digest TEXT NOT NULL, PRIMARY KEY(skill_id,version))""")
    router = APIRouter(prefix="/api/custom-skills", dependencies=[Depends(owner_auth)])

    @router.post("/review")
    def preview(body: SkillManifest):
        manifest = body.model_dump()
        return {"manifest": manifest, "digest": _hash(manifest), "scope": SKILL_SCOPE,
                "approval_required": True, "installed": False, "permissions": [
                    "Local note or artifact generation", "Unsent email drafts only", "Local reminder only",
                    "No executable code or external action"], **review.issue(SKILL_SCOPE, manifest)}

    @router.post("/import")
    def import_manifest(body: SkillImport):
        manifest = body.manifest.model_dump()
        epoch = review.consume(body.approval_id, SKILL_SCOPE, manifest, body.confirm)
        with engine.tx() as c:
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0] != epoch:
                raise HTTPException(409, "Review cancelled")
            if c.execute("SELECT 1 FROM custom_skill_manifests WHERE skill_id=? AND version=?",
                         (manifest["skill_id"], manifest["version"])).fetchone():
                raise HTTPException(409, "Skill version exists; import a new version")
            if c.execute("SELECT COUNT(*) FROM custom_skill_manifests").fetchone()[0] >= MAX_CUSTOM_SKILLS:
                raise HTTPException(409, "Custom skill version limit reached")
            c.execute("INSERT INTO custom_skill_manifests VALUES(?,?,?,?)",
                      (manifest["skill_id"], manifest["version"], engine.enc(json.dumps(manifest)), _hash(manifest)))
        return {"skill_id": manifest["skill_id"], "version": manifest["version"], "digest": _hash(manifest),
                "installed": True, "executed": False}

    @router.get("")
    def list_manifests():
        with engine.tx() as c:
            return {"skills": [{**json.loads(engine.dec(row["manifest"])), "digest": row["digest"]}
                              for row in c.execute("SELECT * FROM custom_skill_manifests ORDER BY skill_id,version")]}

    @router.post("/{skill_id}/{version}/preview")
    def instantiate(skill_id: str, version: str, values: SkillValues):
        review.epoch()
        with engine.tx() as c:
            row = c.execute("SELECT * FROM custom_skill_manifests WHERE skill_id=? AND version=?", (skill_id, version)).fetchone()
            if row is None:
                raise HTTPException(404, "Custom skill version unavailable")
            manifest = json.loads(engine.dec(row["manifest"]))
            if _hash(manifest) != row["digest"]:
                raise HTTPException(409, "Custom skill integrity check failed")
        try:
            manifest = SkillManifest.model_validate(manifest).model_dump()
            steps = _steps(manifest, values)
        except ValueError as error:
            raise HTTPException(400, "Invalid or unsafe custom skill inputs") from error
        return {"skill_id": skill_id, "version": version, "digest": _hash(manifest), "steps": steps,
                "approval_required": True, "executed": False,
                "notice": "Review exact commands; submit only through the existing workflow approval entry point."}

    app.include_router(router)
