"""Restricted registered sources for a single owner-selected conversation.

No file paths may escape the workspace. Binary sources must be exact generated
artifact IDs; their bytes are only read after the approval is consumed.
"""
from pathlib import Path
import re
from . import document_extract as extract, workspace_files as wf

ARTIFACT_RE=re.compile(r"artifact:([0-9a-f]{32})\Z")
SCOPED_RE=re.compile(r"scope:v1:(global|[0-9a-f]{32})/(.+)\Z")
FORMATS={"docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "pdf":"application/pdf"}

def _table(c,name):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone())

def project(c,sid):
    if _table(c,"project_sessions"):
        row=c.execute("SELECT project_id FROM project_sessions WHERE session_id=?",(sid,)).fetchone()
        if row:return row["project_id"]
    return None

def validate_selector(selector):
    if ARTIFACT_RE.fullmatch(selector):return selector
    return wf.validate_path(selector)

def _owners(c,key,task_id,artifact_id=None):
    owners=set()
    if _table(c,"project_documents"):
        owners.update(row["project_id"] for row in c.execute(
            "SELECT DISTINCT project_id FROM project_documents WHERE source_key=?",(key,)))
    if _table(c,"project_template_runs"):
        owners.update(row["project_id"] for row in c.execute(
            """SELECT project_id FROM project_template_runs WHERE task_id=?
               OR task_id IN (SELECT parent_id FROM workflow_steps WHERE child_id=?)""",(task_id,task_id)))
    if _table(c,"objective_steps") and _table(c,"objective_runs"):
        owners.update(row["project_id"] for row in c.execute(
            """SELECT r.project_id FROM objective_steps s JOIN objective_runs r ON r.id=s.run_id
               WHERE (s.receipt_id=? OR s.receipt_id IN
                   (SELECT parent_id FROM workflow_steps WHERE child_id=?))
               AND r.project_id IS NOT NULL""",(task_id,task_id)))
    if artifact_id and _table(c,"project_research_reports"):
        columns={r["name"] for r in c.execute("PRAGMA table_info(project_research_reports)")}
        wanted=[col for col in ("xlsx_id","pdf_id","docx_id") if col in columns]
        if wanted:
            clause=" OR ".join(col+"=?" for col in wanted)
            owners.update(row["project_id"] for row in c.execute(
                "SELECT project_id FROM project_research_reports WHERE "+clause,(artifact_id,)*len(wanted)))
    return owners

def source(c,sid,selector):
    validate_selector(selector)
    pid=project(c,sid)
    artifact=ARTIFACT_RE.fullmatch(selector)
    if artifact:
        aid=artifact.group(1)
        row=c.execute("SELECT * FROM artifacts WHERE id=?",(aid,)).fetchone()
        if not row:raise KeyError(aid)
        fmt=Path(row["name"]).suffix.lower()[1:]
        if (fmt not in FORMATS or row["mime_type"]!=FORMATS[fmt] or
            row["name"]!=aid+"."+fmt or row["path"]!=row["name"] or
            not 0<row["size"]<=extract.MAX_ARTIFACT):
            raise ValueError("Only bounded registered generated DOCX/PDF artifacts can be attached")
        key=selector
        label=row["name"]
    else:
        row=c.execute("SELECT * FROM workspace_files WHERE path=?",(selector,)).fetchone()
        if not row or row["path"]!=selector:raise KeyError(selector)
        if not 0<row["size"]<=wf.MAX_BYTES:raise ValueError("Registered file exceeds local attachment limit")
        lineage=c.execute("SELECT root_path FROM workspace_revisions WHERE file_path=?",(selector,)).fetchone() if _table(c,"workspace_revisions") else None
        key="workspace:"+(lineage["root_path"] if lineage else selector).casefold()
        fmt=Path(selector).suffix.lower()[1:]
        label=selector
    owners=_owners(c,key,row["task_id"],artifact.group(1) if artifact else None)
    # Global sessions see only unassigned resources; linked sessions see only
    # resources already tied to that exact project. No implicit project import.
    if owners!=({pid} if pid else set()):raise RuntimeError("Registered source is outside this conversation's project scope")
    return row,fmt,pid,label

def read(engine,row,fmt,selector):
    try:
        data=extract.artifact_bytes(engine,row) if ARTIFACT_RE.fullmatch(selector) else wf.read_file(engine.file_root,selector,row["size"],row["digest"])
        return extract.extract(fmt,data)[0]
    except (ValueError,RuntimeError,OSError,UnicodeError) as error:
        raise RuntimeError("Registered attachment integrity or extraction failed") from error

def packed_path(selector,pid):
    return "scope:v1:"+(pid or "global")+"/"+selector

def unpacked_path(path):
    match=SCOPED_RE.fullmatch(path)
    if not match:return path,None,False
    return match.group(2),None if match.group(1)=="global" else match.group(1),True
