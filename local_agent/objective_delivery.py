"""Exact, opt-in, durable objective delivery to one local conversation."""
from __future__ import annotations
from collections import Counter
import json
import re
import uuid
from .engine import now
from .sessions import MAX_MESSAGES
from .text_policy import safe_text
from .attachment_sources import _owners


def initialize(c):
    columns={r["name"] for r in c.execute("PRAGMA table_info(objective_runs)")}
    for name,definition in (("delivery_session","TEXT"),("delivery_epoch","INTEGER"),
                            ("delivery_state","TEXT NOT NULL DEFAULT 'off'"),("delivery_message","TEXT")):
        if name not in columns:
            c.execute("ALTER TABLE objective_runs ADD COLUMN "+name+" "+definition)


def epoch(c):
    row=c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()
    if row is None:raise RuntimeError("Review lifecycle unavailable")
    return row[0]


def target_valid(c,sid,pid):
    if not isinstance(sid,str) or not re.fullmatch(r"[a-f0-9]{32}",sid):
        return False
    row=c.execute("SELECT archived FROM chat_sessions WHERE id=?",(sid,)).fetchone()
    if not row or row["archived"]:
        return False
    link=c.execute("SELECT project_id FROM project_sessions WHERE session_id=?",(sid,)).fetchone()
    return (link["project_id"] if link else None)==pid


def view(row):
    if not row["delivery_session"]:return None
    return {"session_id":row["delivery_session"],"state":row["delivery_state"],"message_id":row["delivery_message"]}


def summary(engine,c,row):
    stages=list(c.execute("SELECT step_id,tool,state,args,result FROM objective_steps WHERE run_id=? ORDER BY ordinal",(row["id"],)))
    count=Counter(s["state"] for s in stages)
    title=engine.dec(row["title"])
    # No model text, fetched text, imported memory or arbitrary result payload in
    # chat. Report only trusted counters, checked artifact IDs and safe checklist
    # items originally included in the owner's exact reviewed plan.
    parts=[f"Background objective {row['state']}: {title}",
           f"Completed {count['completed']} of {len(stages)} stages; failed {count['failed']}; skipped {count['skipped']}; cancelled {count['cancelled']}.",
           f"Objective ID: {row['id']}. Review full recorded receipts in Tasks / One-prompt objective."]
    ids=set()
    for stage in stages:
        if stage["state"]!="completed" or not stage["result"]:continue
        result=json.loads(engine.dec(stage["result"]))
        artifact=result.get("artifact_id")
        if isinstance(artifact,str) and re.fullmatch(r"[a-f0-9]{32}",artifact) and artifact not in ids:
            registered=c.execute("SELECT digest,size,task_id FROM artifacts WHERE id=?",(artifact,)).fetchone()
            # Scope may change while delivery waits for an idle conversation,
            # so check the current provenance before releasing the artifact ID.
            if (registered and _owners(c,"artifact:"+artifact,registered["task_id"],artifact)==({row["project_id"]} if row["project_id"] else set())
                    and result.get("sha256")==registered["digest"] and result.get("bytes")==registered["size"]):
                parts.append(f"Registered artifact: {artifact} ({registered['size']} bytes).")
                ids.add(artifact)
        args=json.loads(engine.dec(stage["args"]))
        if stage["tool"]=="reporting" and args.get("kind")=="checklist":
            expected=[{"number":n,"item":v,"done":False} for n,v in enumerate(args["items"],1)]
            if result.get("checklist")==expected:
                parts.append("Prepared checklist (not executed):")
                for item in expected[:8]:
                    try:parts.append("- "+safe_text(item["item"])[:140])
                    except ValueError:continue
                if len(expected)>8:parts.append("Additional items are in the objective receipt.")
    text="\n".join(parts)
    return text[:1850]


def deliver(engine,c,row):
    """Atomic message insert + delivery marker. No I/O beyond existing DB."""
    if row["delivery_state"]!="pending":return
    if row["delivery_epoch"]!=epoch(c) or engine._stopped(c):
        c.execute("UPDATE objective_runs SET delivery_state='revoked' WHERE id=?",(row["id"],));return
    if row["state"]=="cancelled":
        c.execute("UPDATE objective_runs SET delivery_state='cancelled' WHERE id=?",(row["id"],));return
    if row["state"] not in ("completed","failed"):return
    sid=row["delivery_session"]
    if not target_valid(c,sid,row["project_id"]):
        c.execute("UPDATE objective_runs SET delivery_state='destination_unavailable' WHERE id=?",(row["id"],));return
    # Do not interrupt active model generation; retry when the conversation is idle.
    if c.execute("SELECT 1 FROM chat_messages WHERE session_id=? AND status='pending'",(sid,)).fetchone():return
    if c.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id=?",(sid,)).fetchone()[0]>=MAX_MESSAGES:
        c.execute("UPDATE objective_runs SET delivery_state='message_limit' WHERE id=?",(row["id"],));return
    mid=uuid.uuid4().hex
    text=summary(engine,c,row)
    c.execute("INSERT INTO chat_messages VALUES(?,?,?,?,?,?)",(mid,sid,"assistant",engine.enc(text),now(),"completed"))
    c.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?",(now(),sid))
    c.execute("UPDATE objective_runs SET delivery_state='delivered',delivery_message=? WHERE id=?",(mid,row["id"]))
    engine._event(c,"objective_delivery","Objective receipt delivered to exact reviewed local conversation")


def poll(engine):
    with engine.tx() as c:
        for row in c.execute("SELECT * FROM objective_runs WHERE delivery_state='pending' AND state IN ('completed','failed','cancelled') ORDER BY rowid LIMIT 20").fetchall():
            deliver(engine,c,row)
