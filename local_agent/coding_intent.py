"""One-prompt development for the exact generated arithmetic template only."""
from __future__ import annotations

import difflib
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import time
import uuid
from html.parser import HTMLParser

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from .coding_workbench import Preview, Spec, _generated, _digest, _manifest


class IntentRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    prompt: str=Field(min_length=1,max_length=180)
    workspace_id: str | None=Field(default=None,pattern=r"^[a-f0-9]{32}$")
    interactive: bool=False


class IntentApprove(BaseModel):
    model_config=ConfigDict(extra="forbid")
    approval_token: str=Field(min_length=1,max_length=80)


_INTENT=re.compile(r"(?i)(?:create|build|update|fix) (?:a )?calculator (?:that )?(adds?|subtracts?|multipl(?:y|ies)) (-?\d{1,4}) (?:and|from|by|to) (-?\d{1,4})(?:; expected (-?\d{1,8}))?[.!]?\Z")
_OP={"add":"add","adds":"add","subtract":"subtract","subtracts":"subtract",
     "multiply":"multiply","multiplies":"multiply"}
_SYMBOL={"add":"+","subtract":"Ã¢Ë†â€™","multiply":"Ãƒâ€”"}


def parse_intent(prompt):
    if not isinstance(prompt,str) or not prompt.isascii() or not (m:=_INTENT.fullmatch(prompt.strip())):
        raise HTTPException(422,"Supported prompt: create calculator that adds 2 and 3; expected 5. No arbitrary code or other app types.")
    left,right=int(m[2]),int(m[3])
    # The grammar defines subtraction as left minus right, not natural-language 'from'.
    wording=prompt.lower()
    if " from " in wording or (" to " in wording and not m[1].lower().startswith("add")):
        raise HTTPException(422,"Use unambiguous 'subtracts 9 and 3' (left minus right).")
    try:
        spec=Spec(operation=_OP[m[1].lower()],left=left,right=right).model_dump()
    except ValueError:
        raise HTTPException(422,"Use integer operands between -1000 and 1000.") from None
    expected={"add":left+right,"subtract":left-right,"multiply":left*right}[spec["operation"]]
    if m[4] is not None and int(m[4])!=expected:
        raise HTTPException(422,"Explicit expected result conflicts with the arithmetic intent.")
    return spec,expected


_ACCEPTANCE_SCRIPT=r"""
import json,sys
req=json.load(sys.stdin)
old,wanted=req['current'],req['target']
symbols={'add':'+','subtract':'-','multiply':'*'}
for spec in (old,wanted):
 assert set(spec)=={'operation','left','right'}
 assert spec['operation'] in symbols
 assert all(type(spec[k]) is int and abs(spec[k])<=1000 for k in ('left','right'))
source='def calculate():\n    return '+str(old['left'])+' '+symbols[old['operation']]+' '+str(old['right'])+'\n'
assert req['source']==source
namespace={'__builtins__':{}}
exec(compile(source,'<exact-generated-calculator>','exec'),namespace,namespace)
actual=namespace['calculate']()
a,b=wanted['left'],wanted['right']
expected={'add':a+b,'subtract':a-b,'multiply':a*b}[wanted['operation']]
semantic=old==wanted
print(json.dumps({'syntax':'passed','test':'passed' if actual==expected and semantic else 'failed',
                  'actual':actual,'expected':expected,'semantic_match':semantic}))
"""


class _PreviewParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.result=None
        self._result=False
    def handle_starttag(self,tag,attrs):
        if tag=="output" and dict(attrs).get("id")=="result":
            self._result=True
    def handle_endtag(self,tag):
        if tag=="output":
            self._result=False
    def handle_data(self,data):
        if self._result: self.result=data.strip()


def _artifact(spec,result):
    expression=f"{spec['left']} {_SYMBOL[spec['operation']]} {spec['right']}"
    html=("<!doctype html><html lang='en'><meta charset='utf-8'><title>Verified calculator result</title>"
          "<body><main><h1>Generated arithmetic calculator</h1><p id='expression'>"+expression+"</p>"
          "<p>Verified actual result: <output id='result'>"+str(result)+"</output></p>"
          "<p>Static output of the approved tested program; not an interactive app.</p></main></body></html>")
    parser=_PreviewParser()
    parser.feed(html)
    if parser.result!=str(result):
        raise OSError("Preview parse did not match actual test result.")
    return html.encode("utf-8")


def verify_artifact_record(ident,workspace_id,result,artifact,sha256):
    """Validate exact generated historical preview data, including after restore."""
    if (not isinstance(ident,str) or not re.fullmatch(r"[a-f0-9]{32}",ident)
            or not isinstance(workspace_id,str) or not re.fullmatch(r"[a-f0-9]{32}",workspace_id)
            or not isinstance(result,str) or len(result)>65536 or not isinstance(artifact,bytes)
            or not 1<=len(artifact)<=4096 or not isinstance(sha256,str)):
        raise ValueError("Malformed generated preview record.")
    value=json.loads(result)
    if (not isinstance(value,dict) or value.get("workflow_id")!=ident or value.get("workspace_id")!=workspace_id
            or value.get("status") not in ("verified_static_preview","verified_interactive_preview") or value.get("artifact_sha256")!=sha256
            or value.get("artifact_bytes")!=len(artifact)
            or value.get("artifact_url")!="/api/coding-workbench/workflows/"+ident+"/artifact"):
        raise ValueError("Generated preview identity mismatch.")
    spec=Spec(**value["spec"]).model_dump()
    a,b=spec["left"],spec["right"]
    expected={"add":a+b,"subtract":a-b,"multiply":a*b}[spec["operation"]]
    interactive=value["status"]=="verified_interactive_preview"
    if interactive:
        from .interactive_calculator import artifact as interactive_artifact, verify_receipt
        expected_bytes=interactive_artifact(spec)
        verify_receipt(spec,artifact,value.get("browser_receipt"))
        if value.get("interactive") is not True or value.get("visual_browser_verified") is not True:
            raise ValueError("Interactive status mismatch")
    else:
        expected_bytes=_artifact(spec,expected)
        if value.get("interactive") is not False or value.get("visual_browser_verified") is not False:
            raise ValueError("Static status mismatch")
    if (type(value.get("actual")) is not int or value["actual"]!=expected or value.get("expected")!=expected
            or artifact!=expected_bytes or hashlib.sha256(artifact).hexdigest()!=sha256):
        raise ValueError("Generated preview content mismatch.")
    return value


class IntentWorkflows:
    def __init__(self,worker):
        self.worker=worker
        self.engine=worker.engine
        self.pending={}
        with self.engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS coding_intent_workflows(
                id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,result TEXT NOT NULL,
                artifact BLOB NOT NULL,sha256 TEXT NOT NULL)""")

    def invalidate(self):
        with self.worker.lock:
            self.pending.clear()

    def preview(self,payload):
        desired,expected=parse_intent(payload.prompt)
        with self.worker.lock:
            self.worker._active()
            with self.engine.tx() as db:
                if db.execute("SELECT COUNT(*) FROM coding_intent_workflows").fetchone()[0]>=100:
                    raise HTTPException(409,"Generated workflow preview storage limit reached.")
            ident=payload.workspace_id or uuid.uuid4().hex
            if payload.workspace_id:
                row=self.worker._row(ident)
                root=self.worker._path(row)
                generation=row["generation"]
                old=_generated(row["spec"])
                current_git_diff=self.worker._diff(root)
                _manifest(root,row["manifest"])
            else:
                generation=0
                old={name:b"" for name in _generated(desired)}
                current_git_diff=""
            diff="".join("".join(difflib.unified_diff(data.decode().splitlines(True),
                        _generated(desired)[name].decode().splitlines(True),
                        fromfile="a/"+name if generation else "/dev/null",tofile="b/"+name))
                        for name,data in old.items())
            generated_html=None
            if payload.interactive:
                from .interactive_calculator import artifact, _available
                if not _available():
                    raise HTTPException(503,"Interactive preview requires optional Playwright and Chromium.")
                generated_html=artifact(desired)
            now=time.monotonic()
            self.pending={k:v for k,v in self.pending.items() if v["until"]>now}
            if len(self.pending)>=32:
                raise HTTPException(429,"Too many pending coding workflows.")
            token=secrets.token_urlsafe(32)
            self.pending[token]={"id":ident,"generation":generation,"spec":desired,"expected":expected,"until":now+90,"interactive":payload.interactive,"artifact_sha256":hashlib.sha256(generated_html).hexdigest() if generated_html else None}
            return {"workspace_id":ident,"intent":"generated_arithmetic_calculator","spec":desired,"expected":expected,
                    "current_git_diff":current_git_diff,"approved_diff":diff,
                    "interactive":payload.interactive,"approved_artifact_sha256":hashlib.sha256(generated_html).hexdigest() if generated_html else None,
                    "approved_artifact_diff":"".join(difflib.unified_diff([],generated_html.decode().splitlines(True),fromfile="/dev/null",tofile="verified-interactive-calculator.html")) if generated_html else None,"approval_token":token,"expires_seconds":90,
                    "steps":(["test exact browser template before local changes"] if payload.interactive else [])+["create tested local scaffold" if not generation else "run current generated app against requested behavior",
                             "apply exact displayed declarative fix only when needed",
                             "run approved generated test and acceptance comparison",
                             "commit exact generated diff locally if nonempty",
                             "save verified offline interactive HTML" if payload.interactive else "save verified static HTML output artifact"],
                    "scope":"disposable generated calculator only","executed":False,
                    "arbitrary_code_execution":False,"remote_push_available":False}

    def _acceptance(self,row,target):
        root=self.worker._path(row)
        source=(root/"app.py").read_bytes()
        if source!=_generated(row["spec"])["app.py"]:
            raise OSError("Only exact registered generated source is allowed.")
        executable=str(Path(sys.executable).resolve())
        output,pid=self.worker.runner.run([executable,"-I","-S","-c",_ACCEPTANCE_SCRIPT],root,
              input_bytes=json.dumps({"current":row["spec"],"target":target,"source":source.decode()}).encode())
        info=json.loads(output)
        if info.get("test") not in ("passed","failed") or info.get("syntax")!="passed":
            raise OSError("Unverified acceptance result.")
        _manifest(root,row["manifest"])
        return {"action":"acceptance_test","child_pid":pid,"source_sha256":_digest(source),
                "verified_result":True,**info}

    def _step(self,ident,action,spec=None):
        request=Preview(action=action,workspace_id=None if action=="scaffold" else ident,
                        spec=Spec(**spec) if spec is not None else None)
        p=self.worker.preview(request)
        if action=="scaffold":
            # Exact disposable ID shown in the one-prompt approval.
            self.worker.pending[p["approval_token"]]["id"]=ident
        return self.worker.approve(p["approval_token"])

    def approve(self,token):
        with self.worker.lock:
            self.worker._active()
            plan=self.pending.pop(token,None)
            if plan is None or plan["until"]<=time.monotonic():
                raise HTTPException(403,"Missing, expired or used workflow approval.")
            with self.engine.tx() as db:
                if db.execute("SELECT COUNT(*) FROM coding_intent_workflows").fetchone()[0]>=100:
                    raise HTTPException(409,"Generated workflow preview storage limit reached.")
            ident,target=plan["id"],plan["spec"]
            if plan["generation"]:
                current=self.worker._row(ident)
                if current["generation"]!=plan["generation"]:
                    raise HTTPException(409,"Registered workspace changed; request fresh workflow approval.")
                _manifest(self.worker._path(current),current["manifest"])
            receipts=[]
            browser_receipt=None
            interactive_data=None
            if plan["interactive"]:
                from .interactive_calculator import artifact,accept
                interactive_data=artifact(target)
                if hashlib.sha256(interactive_data).hexdigest()!=plan["artifact_sha256"]:
                    raise OSError("Approved interactive artifact changed.")
                browser_receipt=accept(target,interactive_data,self.worker._active)
                receipts.append(browser_receipt)
            baseline=None
            fixed=False
            if not plan["generation"]:
                result=self._step(ident,"scaffold",target)
                receipts.append(result["receipt"])
            else:
                row=self.worker._row(ident)
                if row["generation"]!=plan["generation"]:
                    raise HTTPException(409,"Registered workspace changed; request fresh workflow approval.")
                baseline=self._acceptance(row,target)
                receipts.append({**baseline,"phase":"initial"})
                if baseline["test"]=="failed":
                    if row["spec"]==target:
                        raise OSError("Unexpected generated failure cannot be repaired automatically.")
                    result=self._step(ident,"edit",target)
                    receipts.append(result["receipt"])
                    fixed=True
                else:
                    result=self.worker.inspect(ident)
            tested=self._step(ident,"test")
            receipts.append(tested["receipt"])
            final=self._acceptance(self.worker._row(ident),target)
            receipts.append({**final,"phase":"final"})
            if final["test"]!="passed" or final["actual"]!=plan["expected"]:
                raise OSError("Acceptance did not pass after bounded generated operations.")
            if tested["git_diff"]:
                committed=self._step(ident,"commit")
                receipts.append(committed["receipt"])
            else:
                committed=tested
            data=interactive_data or _artifact(target,final["actual"])
            digest=hashlib.sha256(data).hexdigest()
            workflow_id=uuid.uuid4().hex
            outcome={"workflow_id":workflow_id,"workspace_id":ident,"status":"verified_interactive_preview" if browser_receipt else "verified_static_preview",
                     "spec":target,"expected":plan["expected"],"actual":final["actual"],
                     "baseline":baseline,"fixed":fixed,"receipts":receipts,
                     "commit_sha":committed["commit_sha"],"branch":committed["branch"],
                     "artifact_sha256":digest,"artifact_bytes":len(data),
                     "artifact_url":"/api/coding-workbench/workflows/"+workflow_id+"/artifact",
                     "artifact_kind":"interactive_verified_offline_html" if browser_receipt else "static_verified_html_output",
                     "visual_browser_verified":bool(browser_receipt),"browser_receipt":browser_receipt,
                     "interactive":bool(browser_receipt),"remote_push_available":False}
            self.worker._active()
            with self.engine.tx() as c:
                if self.engine._stopped(c):
                    raise HTTPException(423,"Emergency STOP active; preview not registered.")
                c.execute("INSERT INTO coding_intent_workflows VALUES (?,?,?,?,?)",
                          (workflow_id,ident,json.dumps(outcome),data,digest))
                stored=c.execute("SELECT artifact FROM coding_intent_workflows WHERE id=?",(workflow_id,)).fetchone()[0]
                if hashlib.sha256(stored).hexdigest()!=digest:
                    raise OSError("Artifact readback failed.")
            return outcome

    def artifact(self,ident):
        if not re.fullmatch(r"[a-f0-9]{32}",ident):
            raise HTTPException(404,"Unknown workflow artifact.")
        with self.engine.tx() as c:
            row=c.execute("SELECT workspace_id,result,artifact,sha256 FROM coding_intent_workflows WHERE id=?",(ident,)).fetchone()
        if row is None:
            raise HTTPException(404,"Unknown workflow artifact.")
        try:
            record=verify_artifact_record(ident,row["workspace_id"],row["result"],row["artifact"],row["sha256"])
        except (ValueError,KeyError,TypeError,OSError):
            raise HTTPException(409,"Artifact integrity could not be verified.") from None
        csp="default-src 'none'; sandbox"
        filename="verified-calculator.html"
        if record["status"]=="verified_interactive_preview":
            from .interactive_calculator import CSP
            csp=CSP+"; sandbox allow-scripts"
            filename="verified-interactive-calculator.html"
        return Response(row["artifact"],media_type="text/html",headers={"Content-Security-Policy":csp,
                "X-Content-Type-Options":"nosniff","Content-Disposition":"attachment; filename="+filename})


def install_intent_routes(app,worker,auth):
    routes=IntentWorkflows(worker)
    deps=[Depends(auth)]
    def checked(fn,*args):
        try: return fn(*args)
        except (ValueError,OSError,RuntimeError,UnicodeError):
            raise HTTPException(409,"Bounded calculator workflow did not complete or verify.") from None
    @app.post("/api/coding-workbench/workflows/preview",dependencies=deps)
    def preview(payload:IntentRequest): return checked(routes.preview,payload)
    @app.post("/api/coding-workbench/workflows/approve",dependencies=deps)
    def approve(payload:IntentApprove): return checked(routes.approve,payload.approval_token)
    @app.get("/api/coding-workbench/workflows/{ident}/artifact",dependencies=deps)
    def artifact(ident:str): return checked(routes.artifact,ident)
    return routes
