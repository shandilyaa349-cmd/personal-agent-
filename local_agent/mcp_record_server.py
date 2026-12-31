"""Read-only MCP server for one exact, owner-reviewed in-memory record dataset.

Fixed bundled executable, no filesystem, URL, environment, credentials or dynamic code.
The dataset and allowed tools arrive in a bounded negotiated initialization extension.
"""
import hashlib
import json
import re
import sys

VERSION = "2025-11-25"
MAX_FRAME = 16384
MAX_CONFIG = 7000
PROFILE = "local_records_v1"
IDENTITY = {"name": "personal-agent-reviewed-records", "version": "1.0.0"}
ALLOWED = ("record_list", "record_metadata", "record_read")
ID_PATTERN = r"^[a-z][a-z0-9_-]{0,31}$"


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def config_valid(config):
    if type(config) is not dict or set(config) != {"records", "allowed_tools"}:
        return False
    records, allowed = config["records"], config["allowed_tools"]
    if type(records) is not list or not 1 <= len(records) <= 8 or type(allowed) is not list:
        return False
    if not 1 <= len(allowed) <= len(ALLOWED) or any(type(v) is not str or v not in ALLOWED for v in allowed):
        return False
    if allowed != sorted(set(allowed)):
        return False
    ids = []
    for record in records:
        if type(record) is not dict or set(record) != {"id", "text"}:
            return False
        rid, content = record["id"], record["text"]
        if type(rid) is not str or not re.fullmatch(ID_PATTERN, rid):
            return False
        if type(content) is not str or not 1 <= len(content) <= 256:
            return False
        if any((ord(c) < 32 and c not in "\n\r\t") or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in content):
            return False
        ids.append(rid)
    return ids == sorted(set(ids)) and len(canonical(config)) <= MAX_CONFIG


def tools_for(config):
    ids = [r["id"] for r in config["records"]]
    metadata = {
        "id": {"type": "string", "enum": ids},
        "utf8_bytes": {"type": "integer", "minimum": 1, "maximum": 1024},
        "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
    }
    tools = {
        "record_list": {
            "description": "List exact owner-approved local record identifiers only.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "outputSchema": {"type": "object", "properties": {"record_ids": {"type": "array", "items": {"type": "string", "enum": ids}, "maxItems": 8}}, "required": ["record_ids"], "additionalProperties": False},
        },
        "record_metadata": {
            "description": "Read length and SHA-256 of one exact approved record; no text returned.",
            "inputSchema": {"type": "object", "properties": {"id": metadata["id"]}, "required": ["id"], "additionalProperties": False},
            "outputSchema": {"type": "object", "properties": metadata, "required": sorted(metadata), "additionalProperties": False},
        },
        "record_read": {
            "description": "Read literal text and verified metadata of one exact approved record.",
            "inputSchema": {"type": "object", "properties": {"id": metadata["id"]}, "required": ["id"], "additionalProperties": False},
            "outputSchema": {"type": "object", "properties": {**metadata, "text": {"type": "string", "maxLength": 256}}, "required": sorted([*metadata, "text"]), "additionalProperties": False},
        },
    }
    return [{"name": name, **tools[name], "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}} for name in config["allowed_tools"]]


def result_for(config, name, args):
    if name not in config["allowed_tools"] or type(args) is not dict:
        raise ValueError("Tool not authorized")
    if name == "record_list":
        if args:
            raise ValueError("No arguments expected")
        return {"record_ids": [r["id"] for r in config["records"]]}
    if set(args) != {"id"} or type(args["id"]) is not str:
        raise ValueError("One exact record ID required")
    for record in config["records"]:
        if args["id"] == record["id"]:
            data = record["text"].encode("utf-8")
            result = {"id": record["id"], "utf8_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            if name == "record_read":
                result["text"] = record["text"]
            return result
    raise ValueError("Record outside reviewed scope")


def reply(ident, result=None, error=None):
    payload = {"jsonrpc": "2.0", "id": ident}
    payload["error" if error else "result"] = error if error else result
    frame = canonical(payload) + b"\n"
    if len(frame) > MAX_FRAME:
        raise ValueError("Output limit exceeded")
    sys.stdout.buffer.write(frame)
    sys.stdout.buffer.flush()


def fail(ident, code, message):
    reply(ident, error={"code": code, "message": message})


def main():
    state = "new"
    config = None
    while True:
        raw = sys.stdin.buffer.readline(MAX_FRAME + 1)
        if not raw or len(raw) > MAX_FRAME or not raw.endswith(b"\n"):
            return
        try:
            request = json.loads(raw)
        except (ValueError, UnicodeError):
            fail(None, -32700, "Invalid JSON")
            continue
        if type(request) is not dict or request.get("jsonrpc") != "2.0" or type(request.get("method")) is not str:
            fail(None, -32600, "Invalid request")
            continue
        method = request["method"]
        if "id" not in request:
            if method == "notifications/initialized" and state == "initialized" and set(request) == {"jsonrpc", "method"}:
                state = "ready"
            continue
        ident = request["id"]
        params = request.get("params", {})
        if type(ident) is not int or type(params) is not dict:
            fail(None, -32600, "Invalid request")
            continue
        if method == "initialize" and state == "new":
            caps = params.get("capabilities")
            extension = caps.get("experimental") if type(caps) is dict and set(caps) == {"experimental"} else None
            candidate = extension.get(PROFILE) if type(extension) is dict and set(extension) == {PROFILE} else None
            if params.get("protocolVersion") != VERSION or not config_valid(candidate) or type(params.get("clientInfo")) is not dict:
                fail(ident, -32602, "Invalid reviewed configuration")
                continue
            config = candidate
            state = "initialized"
            reply(ident, {"protocolVersion": VERSION, "serverInfo": IDENTITY, "capabilities": {"tools": {"listChanged": False}}})
        elif state != "ready":
            fail(ident, -32600, "Initialize first")
        elif method == "ping" and not params:
            reply(ident, {})
        elif method == "tools/list" and not params:
            reply(ident, {"tools": tools_for(config)})
        elif method == "tools/call" and set(params) == {"name", "arguments"} and type(params["name"]) is str:
            try:
                data = result_for(config, params["name"], params["arguments"])
            except ValueError:
                fail(ident, -32602, "Tool or record outside reviewed scope")
                continue
            reply(ident, {"content": [{"type": "text", "text": canonical(data).decode("ascii")}], "structuredContent": data, "isError": False})
        else:
            fail(ident, -32601, "Method or parameters not supported")


if __name__ == "__main__":
    main()
