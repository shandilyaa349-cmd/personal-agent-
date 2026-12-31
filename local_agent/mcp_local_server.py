"""Bundled MCP 2025-11-25 stdio server; synthetic fixture reads and local text checksum.

No imports from the host application, no environment access, no dynamic paths,
network, subprocess, credentials, tools registration or user-supplied scripts.
"""
import hashlib
import json
import sys

VERSION = "2025-11-25"
MAX_FRAME = 16384
FIXTURES = {
    "sample-checklist": "Synthetic workspace checklist\n- Verify a source\n- Review exact action\n- Record result",
    "sample-note": "Synthetic workspace note. No user data or external account access.",
}
TOOLS = [
    {"name": "workspace_fixture_list", "description": "List bundled synthetic workspace fixture identifiers only.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "workspace_fixture_read", "description": "Read one bundled synthetic workspace fixture by exact identifier.",
     "inputSchema": {"type": "object", "properties": {"fixture_id": {"type": "string", "enum": sorted(FIXTURES)}},
                     "required": ["fixture_id"], "additionalProperties": False}},
    {"name": "text_sha256", "description": "Compute SHA-256 of exact owner-approved UTF-8 text locally.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 512}},
                     "required": ["text"], "additionalProperties": False}},
]
TOOLS[0]["outputSchema"] = {"type": "object", "properties": {"fixture_ids": {"type": "array", "items": {"type": "string"}}, "synthetic": {"const": True}}, "required": ["fixture_ids", "synthetic"], "additionalProperties": False}
TOOLS[1]["outputSchema"] = {"type": "object", "properties": {"fixture_id": {"type": "string"}, "text": {"type": "string"}, "synthetic": {"const": True}}, "required": ["fixture_id", "text", "synthetic"], "additionalProperties": False}
TOOLS[2]["outputSchema"] = {"type": "object", "properties": {"sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "utf8_bytes": {"type": "integer", "minimum": 1, "maximum": 2048}, "synthetic": {"const": False}}, "required": ["sha256", "utf8_bytes", "synthetic"], "additionalProperties": False}


def valid_args(name, arguments):
    if type(arguments) is not dict:
        return False
    if name == "workspace_fixture_list":
        return not arguments
    if name == "workspace_fixture_read":
        return set(arguments) == {"fixture_id"} and type(arguments["fixture_id"]) is str and arguments["fixture_id"] in FIXTURES
    if name == "text_sha256":
        if set(arguments) != {"text"} or type(arguments["text"]) is not str or not 1 <= len(arguments["text"]) <= 512:
            return False
        try:
            return 1 <= len(arguments["text"].encode("utf-8")) <= 2048
        except UnicodeEncodeError:
            return False
    return False


def result_for(name, arguments):
    if not valid_args(name, arguments):
        raise ValueError("Invalid reviewed tool input")
    if name == "workspace_fixture_list":
        data = {"fixture_ids": sorted(FIXTURES), "synthetic": True}
    elif name == "workspace_fixture_read":
        data = {"fixture_id": arguments["fixture_id"], "text": FIXTURES[arguments["fixture_id"]], "synthetic": True}
    else:
        payload = arguments["text"].encode("utf-8")
        data = {"sha256": hashlib.sha256(payload).hexdigest(), "utf8_bytes": len(payload), "synthetic": False}
    return {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data, "isError": False}


def reply(identifier, result=None, error=None):
    packet = {"jsonrpc": "2.0", "id": identifier}
    packet["error" if error else "result"] = error if error else result
    sys.stdout.buffer.write(json.dumps(packet, separators=(",", ":"), ensure_ascii=True).encode() + b"\n")
    sys.stdout.buffer.flush()


def error(identifier, code, message):
    reply(identifier, error={"code": code, "message": message})


def main():
    state = "new"
    while True:
        raw = sys.stdin.buffer.readline(MAX_FRAME + 1)
        if not raw:
            return
        if len(raw) > MAX_FRAME or not raw.endswith(b"\n"):
            # Never accept or retain unbounded frames.
            return
        try:
            req = json.loads(raw)
        except (ValueError, UnicodeError):
            error(None, -32700, "Parse error")
            continue
        if type(req) is not dict or req.get("jsonrpc") != "2.0" or type(req.get("method")) is not str:
            error(None, -32600, "Invalid request")
            continue
        identifier = req.get("id")
        method = req["method"]
        params = req.get("params", {})
        # Notifications are deliberately not replied to. Handshake required before tools.
        if "id" not in req:
            if method == "notifications/initialized" and state == "initialized":
                state = "ready"
            continue
        if type(identifier) not in (str, int) or type(params) is not dict:
            error(None, -32600, "Invalid request")
            continue
        if method == "initialize" and state == "new":
            if type(params.get("protocolVersion")) is not str or type(params.get("clientInfo")) is not dict or type(params.get("capabilities")) is not dict:
                error(identifier, -32602, "Invalid initialization")
                continue
            state = "initialized"
            reply(identifier, {"protocolVersion": VERSION, "capabilities": {"tools": {"listChanged": False}},
                               "serverInfo": {"name": "personal-agent-reviewed-fixtures", "version": "1.0.0"}})
        elif method == "ping":
            reply(identifier, {})
        elif state != "ready":
            error(identifier, -32600, "Initialize first")
        elif method == "tools/list":
            if params:
                error(identifier, -32602, "No pagination")
            else:
                reply(identifier, {"tools": TOOLS})
        elif method == "tools/call":
            if set(params) != {"name", "arguments"} or type(params.get("name")) is not str or not valid_args(params["name"], params["arguments"]):
                error(identifier, -32602, "Unknown tool or invalid reviewed input")
            else:
                reply(identifier, result_for(params["name"], params["arguments"]))
        else:
            error(identifier, -32601, "Method not found")


if __name__ == "__main__":
    main()
