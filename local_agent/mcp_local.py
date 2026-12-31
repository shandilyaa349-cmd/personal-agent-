"""Narrow MCP client over fixed stdio. No configured commands, URLs or arbitrary tools."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from .mcp_local_server import TOOLS, VERSION, MAX_FRAME, FIXTURES, valid_args

SCOPE = "local-stdio:synthetic-fixtures.read"
HASH_SCOPE = "local-stdio:text-integrity.compute"


def tool_scope(name):
    return HASH_SCOPE if name == "text_sha256" else SCOPE

APPROVAL_TTL = 120
MAX_PENDING = 16
TIMEOUT = 12


class MCPError(RuntimeError):
    pass


class OwnerReview:
    """One-time exact owner-reviewed payloads, no persistence of tickets."""
    def __init__(self, engine):
        self.engine = engine
        self.pending = {}
        self.lock = threading.Lock()
        with engine.tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS local_review_epoch(id INTEGER PRIMARY KEY CHECK(id=1),epoch INTEGER NOT NULL)")
            c.execute("INSERT OR IGNORE INTO local_review_epoch VALUES(1,0)")
            c.execute("""CREATE TRIGGER IF NOT EXISTS local_review_stop
                AFTER UPDATE OF value ON settings WHEN NEW.key='stopped' AND NEW.value=1
                BEGIN UPDATE local_review_epoch SET epoch=epoch+1 WHERE id=1; END""")

    def epoch(self):
        with self.engine.tx() as c:
            if self.engine._stopped(c):
                raise HTTPException(409, "Emergency stop active")
            return c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]

    def valid(self, epoch):
        try:
            return self.epoch() == epoch
        except HTTPException:
            return False

    def issue(self, scope, data):
        epoch = self.epoch()
        canon = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        now = time.monotonic()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now and v[1] == epoch}
            if len(self.pending) >= MAX_PENDING:
                raise HTTPException(429, "Too many pending reviews")
            key = secrets.token_urlsafe(32)
            self.pending[key] = (now + APPROVAL_TTL, epoch, scope, canon)
        # The outer preview returns its existing exact target/payload fields.
        # This common descriptor is a receipt, not a new authorization method.
        # UTC time is display-only; enforcement remains monotonic server-side.
        summary = {"scope": scope, "payload_sha256": hashlib.sha256(canon.encode("utf-8")).hexdigest(),
                   "canonical_payload_bytes": len(canon.encode("utf-8")),
                   "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=APPROVAL_TTL)).isoformat(),
                   "expires_in_seconds": APPROVAL_TTL, "one_use": True}
        return {"approval_id": key, "expires_in": APPROVAL_TTL, "review_descriptor": summary}

    def consume(self, key, scope, data, confirm):
        if confirm is not True:
            raise HTTPException(409, "Explicit exact approval required")
        epoch = self.epoch()
        canon = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        with self.lock:
            found = self.pending.get(key)
            if found is None or found[0] <= time.monotonic() or found[1:] != (epoch, scope, canon):
                raise HTTPException(403, "Approval expired, invalid or does not match the reviewed action")
            del self.pending[key]
        if not self.valid(epoch):
            raise HTTPException(409, "Review cancelled")
        return epoch


class StdioClient:
    """One fixed child process per operation. No ambient credentials or user command."""
    def __init__(self, cancelled):
        self.cancelled = cancelled
        self.deadline = time.monotonic() + TIMEOUT
        self.process = None
        self.frames = queue.Queue(maxsize=4)
        self.reader = None
        self.next_id = 0

    def _read(self):
        try:
            while self.process is not None:
                line = self.process.stdout.readline(MAX_FRAME + 1)
                if not line or len(line) > MAX_FRAME or not line.endswith(b"\n"):
                    self.frames.put_nowait(None)
                    return
                self.frames.put_nowait(line)
        except (OSError, ValueError, queue.Full):
            return

    def check(self):
        if self.cancelled():
            raise MCPError("Local MCP operation cancelled")
        if time.monotonic() >= self.deadline:
            raise MCPError("Local MCP operation timed out")

    def _server_script(self):
        return Path(__file__).resolve().with_name("mcp_local_server.py")

    def __enter__(self):
        self.check()
        script = self._server_script()
        if not script.is_file():
            raise MCPError("Bundled MCP server unavailable")
        # The child receives neither credential-vault environment nor app token,
        # data directory, arbitrary cwd, shell, URL or caller-chosen executable.
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        try:
            self.process = subprocess.Popen([sys.executable, "-I", "-S", str(script)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=str(script.parent), env=env, shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.reader = threading.Thread(target=self._read, daemon=True)
            self.reader.start()
        except (OSError, RuntimeError) as error:
            self.close()
            raise MCPError("Bundled MCP server unavailable") from error
        return self

    def close(self):
        if self.process is None:
            return
        try:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if self.reader is not None and self.reader.is_alive():
            self.reader.join(timeout=1)
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                stream.close()

    def __exit__(self, *exc):
        self.close()

    def send(self, packet):
        self.check()
        frame = json.dumps(packet, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
        if len(frame) > MAX_FRAME:
            raise MCPError("MCP frame limit exceeded")
        try:
            self.process.stdin.write(frame)
            self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise MCPError("Bundled MCP transport failed") from error

    def request(self, method, params=None):
        self.next_id += 1
        ident = self.next_id
        self.send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})
        while True:
            self.check()
            try:
                raw = self.frames.get(timeout=.05)
            except queue.Empty:
                if self.process.poll() is not None and self.frames.empty():
                    raise MCPError("Bundled MCP server exited")
                continue
            if raw is None:
                raise MCPError("Invalid MCP framing or server exit")
            try:
                obj = json.loads(raw)
            except (ValueError, UnicodeError) as error:
                raise MCPError("Invalid MCP response") from error
            if (type(obj) is not dict or set(obj) != {"jsonrpc", "id", "result"} or obj["jsonrpc"] != "2.0"
                    or type(obj["id"]) is not int or obj["id"] != ident or type(obj["result"]) is not dict):
                raise MCPError("Unexpected MCP response")
            self.check()
            return obj["result"]

    def discover(self):
        result = self.request("initialize", {"protocolVersion": VERSION,
                        "clientInfo": {"name": "personal-agent-local", "version": "1.0.0"}, "capabilities": {}})
        if (result.get("protocolVersion") != VERSION or
                result.get("serverInfo") != {"name": "personal-agent-reviewed-fixtures", "version": "1.0.0"} or
                result.get("capabilities") != {"tools": {"listChanged": False}}):
            raise MCPError("Unreviewed MCP server identity or capability")
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        listing = self.request("tools/list")
        if listing != {"tools": TOOLS}:
            raise MCPError("Unreviewed MCP tool schema")
        return {"protocol_version": VERSION, "server": result["serverInfo"], "tools": listing["tools"],
                "scope": SCOPE, "tool_scopes": {t["name"]: tool_scope(t["name"]) for t in TOOLS}, "transport": "bundled_stdio", "contains_synthetic_tools": True, "has_real_local_tools": True}

    def call(self, name, arguments):
        if not valid_args(name, arguments):
            raise MCPError("Invalid reviewed MCP tool input")
        self.discover()
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        if set(result) != {"content", "structuredContent", "isError"} or result["isError"] is not False:
            raise MCPError("MCP tool failed")
        content = result["content"]
        if (type(content) is not list or len(content) != 1 or type(content[0]) is not dict or
                set(content[0]) != {"type", "text"} or content[0]["type"] != "text" or
                type(content[0]["text"]) is not str or len(content[0]["text"]) > 2048):
            raise MCPError("Unexpected MCP tool output")
        data = result["structuredContent"]
        try:
            text_data = json.loads(content[0]["text"])
        except (ValueError, UnicodeError) as error:
            raise MCPError("Invalid MCP structured output") from error
        if type(data) is not dict or type(text_data) is not dict or json.dumps(data, sort_keys=True) != json.dumps(text_data, sort_keys=True):
            raise MCPError("MCP structured output is inconsistent")
        if name == "workspace_fixture_list":
            expected = {"fixture_ids": sorted(FIXTURES), "synthetic": True}
        elif name == "workspace_fixture_read":
            expected = {"fixture_id": arguments["fixture_id"], "text": FIXTURES[arguments["fixture_id"]], "synthetic": True}
        else:
            payload = arguments["text"].encode("utf-8")
            expected = {"sha256": hashlib.sha256(payload).hexdigest(), "utf8_bytes": len(payload), "synthetic": False}
        if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise MCPError("MCP tool result failed independent verification")
        # Model instructions in tool output are never executed. This is a read result only.
        self.check()
        return result


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=50)
    arguments: dict[str, str] = Field(max_length=1)


class ToolCall(ToolInput):
    approval_id: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: StrictBool


def install_mcp(app, engine, owner_auth):
    from fastapi import Depends
    review = OwnerReview(engine)
    app.state.local_review = review
    router = APIRouter(prefix="/api/mcp", dependencies=[Depends(owner_auth)])
    slots = threading.BoundedSemaphore(2)
    app.state.mcp_slots = slots

    def run(epoch, callback):
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "Local MCP is busy")
        try:
            with StdioClient(lambda: not review.valid(epoch)) as client:
                result = callback(client)
            if not review.valid(epoch):
                raise HTTPException(409, "Local MCP operation cancelled")
            return result
        except MCPError as error:
            if not review.valid(epoch):
                raise HTTPException(409, "Local MCP operation cancelled") from error
            raise HTTPException(502, str(error)) from error
        finally:
            slots.release()

    @router.get("/discover")
    def discover():
        return run(review.epoch(), lambda c: c.discover())

    @router.get("/health")
    def health():
        data = run(review.epoch(), lambda c: c.discover())
        return {"status": "live_local_discovery_passed", "server": data["server"], "tool_count": len(data["tools"]),
                "transport": data["transport"], "external_server_checked": False, "network_used": False}

    @router.post("/preview")
    def preview(body: ToolInput):
        if not valid_args(body.name, body.arguments):
            raise HTTPException(400, "Unknown MCP tool or invalid schema")
        exact = {"name": body.name, "arguments": body.arguments}
        return {"scope": tool_scope(body.name), "tool": exact, "approval_required": True, "executed": False,
                **review.issue(tool_scope(body.name), exact)}

    @router.post("/call")
    def call(body: ToolCall):
        if not valid_args(body.name, body.arguments):
            raise HTTPException(400, "Unknown MCP tool or invalid schema")
        exact = {"name": body.name, "arguments": body.arguments}
        epoch = review.consume(body.approval_id, tool_scope(body.name), exact, body.confirm)
        result = run(epoch, lambda c: c.call(body.name, body.arguments))
        return {"scope": tool_scope(body.name), "tool": body.name, "executed": True, "synthetic": result["structuredContent"]["synthetic"], "result": result}

    app.include_router(router)
    return review
