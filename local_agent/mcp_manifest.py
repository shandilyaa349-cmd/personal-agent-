"""Owner-reviewed configurable MCP manifests: fixed read-only records server profile."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from .engine import now, safe_text
from .mcp_local import MCPError, StdioClient
from .mcp_spec_generator import PROFILE as GENERATION_PROFILE, compile_spec
from .mcp_manifest_contract import IDENTITY, PROFILE, VERSION, canonical, config_valid, tools_for

SERVER_SHA256 = "ed98197476734e058c960b92cbcd64beb4fc7ef217a078011d42d8cb5fdbed17"
MANIFEST_SCOPE = "local:mcp.manifest"
HEALTH_SCOPE = "local:mcp.health.read"
ENABLE_SCOPE = "local:mcp.enable"
DISABLE_SCOPE = "local:mcp.disable"
CALL_SCOPE = "local:mcp.tool.read"
ToolName = Literal["record_list", "record_metadata", "record_read"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Record(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    text: str = Field(min_length=1, max_length=256)


class Draft(StrictModel):
    connector_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,39}$")
    server_profile: Literal["local_records_v1"]
    records: list[Record] = Field(min_length=1, max_length=8)
    allowed_tools: list[ToolName] = Field(min_length=1, max_length=3)
    generation_profile: Literal["strict_records_v1"] | None = None


class Specification(StrictModel):
    spec: str = Field(min_length=1,max_length=3000)


class Approval(StrictModel):
    approval_id: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirm: StrictBool


class Install(Approval):
    draft: Draft


class Call(StrictModel):
    name: ToolName
    arguments: dict[str, str] = Field(max_length=1)


class ApprovedCall(Call, Approval):
    pass


class Disable(StrictModel):
    confirm: StrictBool


def manifest(draft):
    records = []
    for record in draft.records:
        try:
            if safe_text(record.text) != record.text:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Use exact non-sensitive local record text") from None
        records.append(record.model_dump())
    if len({r["id"] for r in records}) != len(records) or len(set(draft.allowed_tools)) != len(draft.allowed_tools):
        raise HTTPException(400, "Duplicate record or tool identity")
    config = {"records": sorted(records, key=lambda r: r["id"]), "allowed_tools": sorted(draft.allowed_tools)}
    if not config_valid(config):
        raise HTTPException(400, "Local record configuration exceeds bounds")
    value = {"schema_version": 1, "connector_id": draft.connector_id, "server_profile": PROFILE,
            "server": IDENTITY, "protocol_version": VERSION, "transport": "stdio", "source_sha256": SERVER_SHA256,
            "scope": "exact owner-approved in-memory records only", "auth": {"type": "none", "credential_storage": "none"},
            "config": config, "tools": tools_for(config),
            "test_plan": ["source-pinned launch", "MCP initialize, schema discovery and ping", "read-test every reviewed tool", "verify output independently"],
            "dynamic_code": False, "network_used": False, "write_operations": False}
    if draft.generation_profile == GENERATION_PROFILE:
        vectors = []
        for name in config["allowed_tools"]:
            inputs = [{}] if name == "record_list" else [{"id": rec["id"]} for rec in config["records"]]
            for args in inputs:
                vectors.append({"tool": name, "arguments": args, "expected_output_sha256": digest(expected_result(config,name,args))})
        value["schema_version"] = 2
        value["generation"] = {"profile": GENERATION_PROFILE, "auth_configuration": "none (local stdio only)",
                               "test_vectors": vectors, "fixture_count": len(vectors)}
    return value


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def expected_result(config, name, args):
    """Independent host interpretation; never trust child output as instructions."""
    if name not in config["allowed_tools"] or type(args) is not dict:
        raise ValueError
    if name == "record_list":
        if args:
            raise ValueError
        return {"record_ids": [r["id"] for r in config["records"]]}
    if set(args) != {"id"} or type(args["id"]) is not str:
        raise ValueError
    rec = next((r for r in config["records"] if r["id"] == args["id"]), None)
    if rec is None:
        raise ValueError
    data = rec["text"].encode("utf-8")
    result = {"id": rec["id"], "utf8_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if name == "record_read":
        result["text"] = rec["text"]
    return result


class ManifestStdioClient(StdioClient):
    def __init__(self, reviewed, cancelled):
        super().__init__(cancelled)
        self.reviewed = reviewed
        self.discovered = False

    def _server_script(self):
        script = Path(__file__).resolve().with_name("mcp_record_server.py")
        try:
            if script.is_symlink() or not script.is_file() or script.stat().st_size > 32768:
                raise ValueError
            actual = hashlib.sha256(script.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            if actual != SERVER_SHA256 or self.reviewed["source_sha256"] != SERVER_SHA256:
                raise ValueError
        except (OSError, ValueError):
            raise MCPError("Reviewed MCP source integrity failed") from None
        return script

    def discover(self):
        if self.discovered:
            return self.reviewed["tools"]
        result = self.request("initialize", {"protocolVersion": VERSION,
            "clientInfo": {"name": "personal-agent-reviewed", "version": "1.0.0"},
            "capabilities": {"experimental": {PROFILE: self.reviewed["config"]}}})
        if result != {"protocolVersion": VERSION, "serverInfo": IDENTITY, "capabilities": {"tools": {"listChanged": False}}}:
            raise MCPError("Unreviewed MCP server identity")
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if self.request("tools/list") != {"tools": self.reviewed["tools"]} or self.request("ping") != {}:
            raise MCPError("Discovered schema or health did not match reviewed manifest")
        self.discovered = True
        return self.reviewed["tools"]

    def call(self, name, arguments):
        try:
            expected = expected_result(self.reviewed["config"], name, arguments)
        except ValueError:
            raise MCPError("Tool or record outside reviewed scope") from None
        self.discover()
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        try:
            if set(result) != {"content", "structuredContent", "isError"} or result["isError"] is not False:
                raise ValueError
            content = result["content"]
            if type(content) is not list or len(content) != 1 or type(content[0]) is not dict or set(content[0]) != {"type", "text"} or content[0]["type"] != "text":
                raise ValueError
            if type(content[0]["text"]) is not str or len(content[0]["text"]) > 4096:
                raise ValueError
            if canonical(json.loads(content[0]["text"])) != canonical(expected) or canonical(result["structuredContent"]) != canonical(expected):
                raise ValueError
        except (TypeError, ValueError, UnicodeError, KeyError):
            raise MCPError("MCP tool response failed reviewed output verification") from None
        self.check()
        return expected


def install_mcp_manifests(app, engine, auth, review):
    router = APIRouter(prefix="/api/mcp-connectors", dependencies=[Depends(auth)])
    slots = app.state.mcp_slots
    with engine.tx() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS mcp_manifests(
            id TEXT PRIMARY KEY, manifest BLOB NOT NULL, digest TEXT NOT NULL, enabled INTEGER NOT NULL,
            state_revision INTEGER NOT NULL, tested_revision INTEGER, created_at TEXT NOT NULL,
            health_receipt BLOB, call_count INTEGER NOT NULL, last_call_receipt BLOB)""")

    def row(c, cid):
        r = c.execute("SELECT * FROM mcp_manifests WHERE id=?", (cid,)).fetchone()
        if not r:
            raise HTTPException(404, "Unknown reviewed MCP connector")
        try:
            m = json.loads(engine.dec(r["manifest"]))
            rebuilt = manifest(Draft(connector_id=cid, server_profile=m["server_profile"], records=m["config"]["records"], allowed_tools=m["config"]["allowed_tools"], generation_profile=m.get("generation",{}).get("profile")))
            if canonical(rebuilt) != canonical(m) or digest(m) != r["digest"]:
                raise ValueError
            health = json.loads(engine.dec(r["health_receipt"])) if r["health_receipt"] else None
            last = json.loads(engine.dec(r["last_call_receipt"])) if r["last_call_receipt"] else None
            if r["enabled"] and (r["tested_revision"] != r["state_revision"] or not health):
                raise ValueError
        except Exception:
            raise HTTPException(409, "Reviewed MCP manifest integrity failed") from None
        return r, m, health, last

    def view(c, cid):
        r, m, health, last = row(c, cid)
        tested = health is not None and r["tested_revision"] == r["state_revision"]
        return {"id": cid, "digest": r["digest"], "enabled": bool(r["enabled"]), "state_revision": r["state_revision"],
                "server_profile": PROFILE, "server": IDENTITY, "transport": "stdio", "source_sha256": SERVER_SHA256,
                "scope": m["scope"], "auth": m["auth"], "record_ids": [rec["id"] for rec in m["config"]["records"]],
                "tools": m["tools"], "health": {"state": "verified_local_test" if tested else "requires_test", "last_receipt": health,
                "currently_connected": False, "remote_health": "not_applicable"},
                "call_count": r["call_count"], "last_call_receipt": last, "network_used": False,
                "generation": m.get("generation")}

    def state(c, cid):
        r, m, _, _ = row(c, cid)
        return {"id": cid, "digest": r["digest"], "state_revision": r["state_revision"], "enabled": bool(r["enabled"])}, m

    def exact_for(cid, kind, body=None):
        with engine.tx() as c:
            exact, m = state(c, cid)
            if kind == "health":
                exact["operation"] = "discover_ping_and_test_all_reviewed_tools"
            elif kind == "enable":
                r, _, h, _ = row(c, cid)
                if r["enabled"] or not h or r["tested_revision"] != r["state_revision"]:
                    raise HTTPException(409, "Run a fresh approved live connector test before enable")
                exact["operation"] = "enable"
            elif kind == "disable":
                if not exact["enabled"]:
                    raise HTTPException(409, "Reviewed MCP connector is already disabled")
                exact.update({"operation":"disable", "tool_names":m["config"]["allowed_tools"],
                              "record_ids":[r["id"] for r in m["config"]["records"]], "scope":m["scope"]})
            elif kind == "call":
                if not exact["enabled"]:
                    raise HTTPException(403, "Enable the tested MCP connector before calling")
                try:
                    expected_result(m["config"], body.name, body.arguments)
                except ValueError:
                    raise HTTPException(400, "Tool arguments outside reviewed manifest") from None
                exact.update({"operation": "call", "name": body.name, "arguments": body.arguments})
            return exact, m

    def still_current(c, exact, epoch):
        current, _ = state(c, exact["id"])
        return (not engine._stopped(c) and c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0] == epoch
                and all(current[k] == exact[k] for k in current))

    def run(exact, m, epoch, callback):
        def cancelled():
            with engine.tx() as c:
                try:
                    return not still_current(c, exact, epoch)
                except HTTPException:
                    return True
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "Local MCP is busy")
        try:
            with ManifestStdioClient(m, cancelled) as client:
                output = callback(client)
            if cancelled():
                raise HTTPException(409, "MCP connector review cancelled")
            return output
        except MCPError as error:
            raise HTTPException(409 if cancelled() else 502, "Reviewed connector cancelled or failed validation") from error
        finally:
            slots.release()

    @router.get("")
    def listing():
        with engine.tx() as c:
            return {"connectors": [view(c, r["id"]) for r in c.execute("SELECT id FROM mcp_manifests ORDER BY rowid DESC")],
                    "allowed_server_profiles": [PROFILE], "external_servers_supported": False}

    @router.post("/generate/review")
    def generate_specification(body: Specification):
        try:
            generated = compile_spec(body.spec)
        except ValueError as error:
            raise HTTPException(400,str(error)) from None
        try:
            draft = Draft(**generated)
        except ValueError:
            raise HTTPException(400, "Generated specification exceeds allowed bounds") from None
        m = manifest(draft)
        return {"draft":draft.model_dump(),"manifest":m,"digest":digest(m),"installed":False,
                "executed":False,**review.issue(MANIFEST_SCOPE,m)}

    @router.post("/review")
    def review_manifest(draft: Draft):
        m = manifest(draft)
        return {"manifest": m, "digest": digest(m), "installed": False, "executed": False, **review.issue(MANIFEST_SCOPE, m)}

    @router.post("/install")
    def install(body: Install):
        m = manifest(body.draft)
        epoch = review.consume(body.approval_id, MANIFEST_SCOPE, m, body.confirm)
        with engine.tx() as c:
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0] != epoch:
                raise HTTPException(409, "MCP manifest review cancelled")
            if c.execute("SELECT count(*) FROM mcp_manifests").fetchone()[0] >= 12 or c.execute("SELECT 1 FROM mcp_manifests WHERE id=?", (m["connector_id"],)).fetchone():
                raise HTTPException(409, "MCP manifest limit or duplicate identity")
            c.execute("INSERT INTO mcp_manifests VALUES(?,?,?,0,0,NULL,?,NULL,0,NULL)",
                      (m["connector_id"], engine.enc(canonical(m).decode("ascii")), digest(m), now()))
            return view(c, m["connector_id"])

    @router.post("/{cid}/health/preview")
    def health_preview(cid: str):
        exact, m = exact_for(cid, "health")
        return {"exact": exact, "tool_names": m["config"]["allowed_tools"], "record_ids": [x["id"] for x in m["config"]["records"]],
                "generated_test_vectors": m.get("generation",{}).get("test_vectors",[]),
                "executed": False, **review.issue(HEALTH_SCOPE, exact)}

    @router.post("/{cid}/health")
    def health(cid: str, body: Approval):
        exact, m = exact_for(cid, "health")
        epoch = review.consume(body.approval_id, HEALTH_SCOPE, exact, body.confirm)
        def acceptance(client):
            schemas = client.discover()
            first = m["config"]["records"][0]["id"]
            proofs = []
            if m.get("generation"):
                vectors = m["generation"]["test_vectors"]
                for vector in vectors:
                    name,args=vector["tool"],vector["arguments"]
                    result=client.call(name,args)
                    output_hash=digest(result)
                    if output_hash != vector["expected_output_sha256"]:
                        raise MCPError("Generated test did not match reviewed expected result")
                    proofs.append({"tool":name,"input_sha256":digest(args),"output_sha256":output_hash})
            else:
                for name in m["config"]["allowed_tools"]:
                    args = {} if name == "record_list" else {"id": first}
                    result = client.call(name, args)
                    proofs.append({"tool": name, "input_sha256": digest(args), "output_sha256": digest(result)})
            return {"status": "live_local_discovery_ping_and_tool_tests_passed", "schema_count": len(schemas),
                    "schema_sha256": digest(schemas), "tool_tests": proofs, "tested_at": now(), "network_used": False}
        proof = run(exact, m, epoch, acceptance)
        with engine.tx() as c:
            if not still_current(c, exact, epoch):
                raise HTTPException(409, "MCP health result discarded")
            c.execute("UPDATE mcp_manifests SET health_receipt=?,tested_revision=state_revision WHERE id=?",
                      (engine.enc(canonical(proof).decode("ascii")), cid))
            return view(c, cid)

    @router.post("/{cid}/enable/preview")
    def enable_preview(cid: str):
        exact, _ = exact_for(cid, "enable")
        return {"exact": exact, "executed": False, **review.issue(ENABLE_SCOPE, exact)}

    @router.post("/{cid}/enable")
    def enable(cid: str, body: Approval):
        exact, _ = exact_for(cid, "enable")
        epoch = review.consume(body.approval_id, ENABLE_SCOPE, exact, body.confirm)
        with engine.tx() as c:
            if not still_current(c, exact, epoch):
                raise HTTPException(409, "MCP enable review cancelled")
            c.execute("UPDATE mcp_manifests SET enabled=1,state_revision=state_revision+1,tested_revision=state_revision+1 WHERE id=?", (cid,))
            return view(c, cid)

    @router.post("/{cid}/call/preview")
    def call_preview(cid: str, body: Call):
        exact, _ = exact_for(cid, "call", body)
        return {"exact": exact, "executed": False, **review.issue(CALL_SCOPE, exact)}

    @router.post("/{cid}/call")
    def call(cid: str, body: ApprovedCall):
        exact, m = exact_for(cid, "call", body)
        epoch = review.consume(body.approval_id, CALL_SCOPE, exact, body.confirm)
        output = run(exact, m, epoch, lambda client: client.call(body.name, body.arguments))
        proof = {"status": "actual_local_read_verified", "tool": body.name, "input_sha256": digest(body.arguments),
                 "output_sha256": digest(output), "tested_at": now(), "network_used": False, "write_performed": False}
        with engine.tx() as c:
            if not still_current(c, exact, epoch):
                raise HTTPException(409, "MCP read result discarded")
            c.execute("UPDATE mcp_manifests SET call_count=call_count+1,last_call_receipt=? WHERE id=?",
                      (engine.enc(canonical(proof).decode("ascii")), cid))
        return {"receipt": proof, "structuredContent": output, "untrusted_content": True, "executed": True}

    def disable_current(c, cid):
        row(c, cid)
        c.execute("UPDATE mcp_manifests SET enabled=0,state_revision=state_revision+1,tested_revision=NULL WHERE id=?", (cid,))
        return view(c, cid)

    @router.post("/{cid}/disable/preview")
    def disable_preview(cid: str):
        exact, _ = exact_for(cid, "disable")
        return {"exact":exact, "executed":False, **review.issue(DISABLE_SCOPE, exact)}

    @router.post("/{cid}/disable/reviewed")
    def disable_reviewed(cid: str, body: Approval):
        exact, _ = exact_for(cid, "disable")
        epoch = review.consume(body.approval_id, DISABLE_SCOPE, exact, body.confirm)
        with engine.tx() as c:
            if not still_current(c, exact, epoch):
                raise HTTPException(409, "MCP disable review cancelled")
            return disable_current(c, cid)

    @router.post("/{cid}/disable")
    def disable(cid: str, body: Disable):
        # Immediate owner revocation stays available during STOP: this can
        # only reduce permissions and cannot issue or extend authorization.
        if body.confirm is not True:
            raise HTTPException(409, "Explicit disable confirmation required")
        with engine.tx() as c:
            return disable_current(c, cid)

    app.include_router(router)
