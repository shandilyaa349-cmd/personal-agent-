"""Versioned project workflow snapshots, immutable and encrypted at rest."""
import hashlib
import hmac
import json

MAX_TEMPLATE_VERSIONS = 50


def _identity(engine, row, *, history):
    return {
        "project_id": row["project_id"],
        "template_id": row["template_id"] if history else row["id"],
        "revision": row["revision"],
        "title": engine.dec(row["title"]),
        "steps": json.loads(engine.dec(row["steps"])),
        "enabled": bool(row["enabled"]),
        "updated_at": row["updated_at"],
    }


def _digest(engine, identity, origin):
    payload=json.dumps([identity,origin],sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    return hmac.new(engine.key_material,b"project-template-version/v1:"+payload,hashlib.sha256).hexdigest()


def initialize(c,engine):
    c.execute("""CREATE TABLE IF NOT EXISTS project_template_versions(
        project_id TEXT NOT NULL, template_id TEXT NOT NULL, revision INTEGER NOT NULL,
        title BLOB NOT NULL,steps BLOB NOT NULL,enabled INTEGER NOT NULL,updated_at TEXT NOT NULL,
        origin TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(project_id,template_id,revision))""")
    for row in c.execute("SELECT * FROM project_templates").fetchall():
        known=c.execute("""SELECT COUNT(*) FROM project_template_versions
                           WHERE project_id=? AND template_id=?""",(row["project_id"],row["id"])).fetchone()[0]
        if not known:
            # The old schema overwrote previous versions. Capture only the
            # actual currently stored row; never invent missing prior history.
            save(c,engine,row,"legacy_current")


def save(c,engine,row,origin):
    ident=_identity(engine,row,history=False)
    versions=c.execute("SELECT COUNT(*) FROM project_template_versions WHERE project_id=? AND template_id=?",
                       (ident["project_id"],ident["template_id"])).fetchone()[0]
    # Reserve the final history slot for disabling, so the safety control
    # remains available even after reaching the edit limit.
    if versions>=MAX_TEMPLATE_VERSIONS or (versions>=MAX_TEMPLATE_VERSIONS-1 and origin!="disabled"):
        raise RuntimeError("Project workflow version limit reached")
    c.execute("""INSERT INTO project_template_versions VALUES(?,?,?,?,?,?,?,?,?)""",
              (ident["project_id"],ident["template_id"],ident["revision"],row["title"],row["steps"],
               int(ident["enabled"]),ident["updated_at"],origin,_digest(engine,ident,origin)))


def verified(engine,row):
    try:
        ident=_identity(engine,row,history=True)
        if row["origin"] not in {"legacy_current","created","revised","disabled"}:
            raise ValueError("origin")
        if not hmac.compare_digest(_digest(engine,ident,row["origin"]),row["digest"]):
            raise ValueError("digest")
        return {**ident,"origin":row["origin"],"digest":row["digest"]}
    except Exception:
        raise RuntimeError("Project workflow version integrity failed") from None


def assert_current(c,engine,row):
    version=c.execute("""SELECT * FROM project_template_versions WHERE project_id=?
                         AND template_id=? AND revision=?""",
                       (row["project_id"],row["id"],row["revision"])).fetchone()
    if not version:
        raise RuntimeError("Project workflow current revision is not tracked")
    saved=verified(engine,version)
    current=_identity(engine,row,history=False)
    if any(saved[k]!=v for k,v in current.items()):
        raise RuntimeError("Project workflow current revision changed outside its history")
    return saved


def listing(c,engine,row):
    assert_current(c,engine,row)
    versions=[verified(engine,v) for v in c.execute("""SELECT * FROM project_template_versions
              WHERE project_id=? AND template_id=? ORDER BY revision DESC""",
              (row["project_id"],row["id"]))]
    # Only the current enabled version can be queued. Old snapshots are evidence.
    return {"template_id":row["id"],"current_revision":row["revision"],"versions":versions,
            "missing_earlier_history":min(v["revision"] for v in versions)>1}
