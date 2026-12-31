"""Narrow typed workflow inputs and separately reviewed local output bindings."""
import hashlib
import hmac
import json
import re
import secrets
import time
from .text_policy import safe_text

FIELDS={"checklist_text","findings_count"}
REVIEW_SECONDS=180
WAITING=("waiting","retry")


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def expand(steps,inputs):
    """Resolve explicit owner-supplied text params before the exact plan digest."""
    if inputs is None:return steps
    if type(inputs) is not dict or not 1<=len(inputs)<=30:raise ValueError("Provide one to thirty named inputs")
    checked={}
    for k,v in inputs.items():
        if type(k) is not str or not re.fullmatch("[a-z][a-z0-9_]{0,31}",k) or type(v) is not str:
            raise ValueError("Named inputs must be bounded text")
        v=safe_text(v)
        if len(v)>1000:raise ValueError("Input too long")
        checked[k]=v
    used=set()
    def replace(value):
        if isinstance(value,dict):
            if set(value)!={"input"} or type(value["input"]) is not str or value["input"] not in checked:
                raise ValueError("Unknown or invalid named input")
            name=value["input"];used.add(name);return checked[name]
        return value
    out=json.loads(json.dumps(steps))
    for s in out:
        a=s.get("args",{})
        if s.get("role")=="document" and a.get("kind")=="note" and "text" in a:a["text"]=replace(a["text"])
        elif s.get("role")=="reporting" and a.get("kind")=="checklist" and isinstance(a.get("items"),list):a["items"]=[replace(v) for v in a["items"]]
    if used!=set(checked):raise ValueError("Unused or unsupported named input")
    return out


def clean_binding(raw,role,args,deps):
    if type(raw) is not dict or set(raw)!={"stage_id","field"} or type(raw["stage_id"]) is not str or raw["stage_id"] not in deps or type(raw["field"]) is not str or raw["field"] not in FIELDS or role!="document" or args.get("kind")!="note":
        raise ValueError("Bind one direct checklist or findings-count output into a local note")
    return dict(raw)


def validate_sources(steps):
    sources={s["id"]:s for s in steps}
    for s in steps:
        b=s.get("bind")
        if not b:continue
        src=sources[b["stage_id"]]
        if b["field"]=="checklist_text" and not (src["role"]=="reporting" and src["args"].get("kind")=="checklist"):
            raise ValueError("Output binding requires a checklist receipt")
        if b["field"]=="findings_count" and src["role"]!="security":
            raise ValueError("Output binding requires a static security receipt")


def initialize(c):
    cols={r["name"] for r in c.execute("PRAGMA table_info(objective_steps)")}
    if "output_binding" not in cols:c.execute("ALTER TABLE objective_steps ADD COLUMN output_binding BLOB")
    if "binding_review" not in cols:c.execute("ALTER TABLE objective_steps ADD COLUMN binding_review BLOB")


def decode(engine,blob):
    return json.loads(engine.dec(blob)) if blob else None


def resolve(store,c,rid,step):
    raw=decode(store.engine,step["output_binding"])
    base=decode(store.engine,step["args"])
    prior=store._dependency(c,rid,step["step_id"],raw["stage_id"])
    if raw["field"]=="checklist_text":
        items=prior.get("checklist")
        if not isinstance(items,list) or not 1<=len(items)<=20:raise ValueError("No eligible checklist receipt")
        lines=[]
        for n,item in enumerate(items,1):
            if type(item) is not dict or item.get("number")!=n or item.get("done") is not False or type(item.get("item")) is not str:raise ValueError("Invalid checklist receipt")
            lines.append(str(n)+". "+safe_text(item["item"]))
        actual="\n".join(lines)
    else:
        items=prior.get("findings")
        if not isinstance(items,list) or len(items)>2000:raise ValueError("No eligible security receipt")
        actual="Static findings count: "+str(len(items))
    text=safe_text(base["text"]+"\n"+actual)
    if len(text)>2000:raise ValueError("Bound note exceeds 2000 characters")
    args={"kind":"note","text":text}
    exact={"plan_hash":store._row(c,rid)["plan_hash"],"stage_id":step["step_id"],"receipt_id":step["receipt_id"],"bind":raw,"dependency_sha256":sha(prior),"args":args}
    return args,exact


def ready(store,c,rid,step):
    if not step["output_binding"] or step["state"] not in WAITING or store._row(c,rid)["state"] not in ("approved","running") or store.engine._stopped(c):
        raise ValueError("Bound stage is not awaiting a local approval")
    deps=decode(store.engine,step["deps"])
    states={r["step_id"]:r["state"] for r in c.execute("SELECT step_id,state FROM objective_steps WHERE run_id=?",(rid,))}
    if not all(states.get(d)=="completed" for d in deps):raise ValueError("Dependency has not executed")
    gate=decode(store.engine,step["branch_gate"])
    if gate:
        findings=store._dependency(c,rid,step["step_id"],gate["stage_id"]).get("findings")
        if not isinstance(findings,list) or bool(findings)!=(gate["predicate"]=="findings_present"):raise ValueError("Stage condition does not match")
    return resolve(store,c,rid,step)


def review_data(store,c,rid,step):
    args,exact=ready(store,c,rid,step)
    previous=decode(store.engine,step["binding_review"])
    if previous and previous["approved"] and previous["expires_at"]>time.time() and previous["exact"]==exact:
        raise ValueError("Exact binding already approved")
    review={"exact":exact,"expires_at":time.time()+REVIEW_SECONDS,"nonce":secrets.token_hex(16)}
    review["review_hash"]=hmac.new(store.engine.key_material,canonical(review),hashlib.sha256).hexdigest()
    review["approved"]=False
    c.execute("UPDATE objective_steps SET binding_review=? WHERE run_id=? AND step_id=?",(store.engine.enc(json.dumps(review)),rid,step["step_id"]))
    return {**review,"executed":False}


def approve(store,c,rid,step,review_hash):
    _,exact=ready(store,c,rid,step)
    review=decode(store.engine,step["binding_review"])
    if not review or review["approved"] or review["expires_at"]<=time.time() or review["exact"]!=exact or not hmac.compare_digest(review["review_hash"],review_hash):
        raise ValueError("Exact bound-stage review expired, changed or already used")
    review["approved"]=True
    c.execute("UPDATE objective_steps SET binding_review=? WHERE run_id=? AND step_id=?",(store.engine.enc(json.dumps(review)),rid,step["step_id"]))


def approved_args(store,c,rid,step):
    args,exact=resolve(store,c,rid,step)
    review=decode(store.engine,step["binding_review"])
    if not review or not review["approved"] or review["expires_at"]<=time.time() or review["exact"]!=exact:return None
    stamp={"bind":exact["bind"],"dependency_sha256":exact["dependency_sha256"],"resolved_args_sha256":sha(args),"review_hash":review["review_hash"]}
    return args,stamp
