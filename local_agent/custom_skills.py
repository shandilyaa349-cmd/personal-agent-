"""Reviewed custom skills: immutable local declarative manifests, no executable content."""
from __future__ import annotations

import hashlib
import json
from .engine import now
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from .engine import safe_text, commands_from_text, plan

SKILL_SCOPE = "local:declarative-skill.import"
STATE_SCOPE = "local:declarative-skill.state"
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


class SkillStateReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: StrictBool


class SkillStateApply(SkillStateReview):
    approval_id: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: StrictBool


class SkillValues(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=700)


def _hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _version_tuple(version):
    return tuple(int(part) for part in version.split("."))


def _assert_upgrade(c, manifest):
    versions = [row[0] for row in c.execute(
        "SELECT version FROM custom_skill_manifests WHERE skill_id=?", (manifest["skill_id"],))]
    try:
        stale=bool(versions) and _version_tuple(manifest["version"]) <= max(_version_tuple(v) for v in versions)
    except (ValueError,TypeError,AttributeError):
        raise HTTPException(409,"Custom skill version history integrity failed") from None
    if stale:
        raise HTTPException(409, "Use a strictly newer immutable skill version")


def _get(c, engine, skill_id, version, require_enabled=False):
    row=c.execute("""SELECT m.*,s.enabled,s.test_count,s.last_test_at,s.updated_at,s.state_revision
        FROM custom_skill_manifests m JOIN custom_skill_status s
          ON m.skill_id=s.skill_id AND m.version=s.version
        WHERE m.skill_id=? AND m.version=?""",(skill_id,version)).fetchone()
    if row is None:
        raise HTTPException(404,"Custom skill version unavailable")
    try:
        manifest=json.loads(engine.dec(row["manifest"]))
        if _hash(manifest)!=row["digest"]:
            raise ValueError("digest")
        manifest=SkillManifest.model_validate(manifest).model_dump()
        if manifest["skill_id"]!=skill_id or manifest["version"]!=version:
            raise ValueError("identity")
    except Exception:
        raise HTTPException(409,"Custom skill integrity check failed") from None
    if require_enabled and not row["enabled"]:
        raise HTTPException(409,"Custom skill version disabled")
    return row,manifest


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
        c.execute("""CREATE TABLE IF NOT EXISTS custom_skill_status(
            skill_id TEXT NOT NULL,version TEXT NOT NULL,enabled INTEGER NOT NULL,
            test_count INTEGER NOT NULL DEFAULT 0,last_test_at TEXT,updated_at TEXT NOT NULL,state_revision INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(skill_id,version))""")
        c.execute("""INSERT OR IGNORE INTO custom_skill_status
            (skill_id,version,enabled,test_count,last_test_at,updated_at,state_revision)
            SELECT skill_id,version,1,0,NULL,?,0 FROM custom_skill_manifests""",(now(),))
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
            _assert_upgrade(c, manifest)
            if c.execute("SELECT COUNT(*) FROM custom_skill_manifests").fetchone()[0] >= MAX_CUSTOM_SKILLS:
                raise HTTPException(409, "Custom skill version limit reached")
            c.execute("INSERT INTO custom_skill_manifests VALUES(?,?,?,?)",
                      (manifest["skill_id"], manifest["version"], engine.enc(json.dumps(manifest)), _hash(manifest)))
            c.execute("INSERT INTO custom_skill_status VALUES(?,?,1,0,NULL,?,0)",
                      (manifest["skill_id"],manifest["version"],now()))
        return {"skill_id": manifest["skill_id"], "version": manifest["version"], "digest": _hash(manifest),
                "installed": True, "executed": False}

    @router.get("")
    def list_manifests():
        with engine.tx() as c:
            result=[]
            for key in c.execute("SELECT skill_id,version FROM custom_skill_manifests ORDER BY skill_id,version").fetchall():
                row,manifest=_get(c,engine,key[0],key[1])
                result.append({**manifest,"digest":row["digest"],"enabled":bool(row["enabled"]),
                               "test_count":row["test_count"],"last_test_at":row["last_test_at"]})
            return {"skills":result}

    def state_identity(skill_id,version,enabled):
        with engine.tx() as c:
            row,_=_get(c,engine,skill_id,version)
            return {"skill_id":skill_id,"version":version,"digest":row["digest"],
                    "previous":bool(row["enabled"]),"enabled":enabled,"state_revision":row["state_revision"]}

    @router.post("/{skill_id}/{version}/state/review")
    def review_state(skill_id: str,version: str, body: SkillStateReview):
        target=state_identity(skill_id,version,body.enabled)
        return {"target":target,"executed":False,"approval_required":True,**review.issue(STATE_SCOPE,target)}

    @router.post("/{skill_id}/{version}/state/apply")
    def apply_state(skill_id: str,version: str,body: SkillStateApply):
        target=state_identity(skill_id,version,body.enabled)
        epoch=review.consume(body.approval_id,STATE_SCOPE,target,body.confirm)
        with engine.tx() as c:
            row,_=_get(c,engine,skill_id,version)
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch or bool(row["enabled"])!=target["previous"] or row["digest"]!=target["digest"] or row["state_revision"]!=target["state_revision"]:
                raise HTTPException(409,"Skill state changed; review again")
            c.execute("UPDATE custom_skill_status SET enabled=?,updated_at=?,state_revision=state_revision+1 WHERE skill_id=? AND version=?",
                      (int(body.enabled),now(),skill_id,version))
        return {**target,"changed":target["previous"]!=body.enabled,"executed":False}

    def dry_run(skill_id,version,values,record):
        epoch=review.epoch()
        with engine.tx() as c:
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
                raise HTTPException(409,"Review cancelled")
            row,manifest=_get(c,engine,skill_id,version,True)
            try:
                steps=_steps(manifest,values)
            except ValueError:
                raise HTTPException(400,"Invalid or unsafe custom skill inputs") from None
            count=row["test_count"]
            if record:
                count+=1
                c.execute("UPDATE custom_skill_status SET test_count=?,last_test_at=? WHERE skill_id=? AND version=?",
                          (count,now(),skill_id,version))
            return {"skill_id":skill_id,"version":version,"digest":row["digest"],"steps":steps,
                    "tested":record,"test_count":count,"executed":False,"approval_required":True,
                    "notice":"Validated commands only. Execution requires existing workflow approval."}

    @router.post("/{skill_id}/{version}/preview")
    def instantiate(skill_id: str, version: str, values: SkillValues):
        return dry_run(skill_id,version,values,False)

    @router.post("/{skill_id}/{version}/test")
    def test_skill(skill_id: str,version: str,values: SkillValues):
        return dry_run(skill_id,version,values,True)

    app.include_router(router)
