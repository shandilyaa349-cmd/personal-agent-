"""Host-side reviewed protocol and schema contract. The child source is never imported."""
import json
import re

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
