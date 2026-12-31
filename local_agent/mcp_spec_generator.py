"""Deterministic, strict owner specification compiler for the one pinned MCP profile."""
from __future__ import annotations
import re

PROFILE = "strict_records_v1"
_TOOL_ID = {"list": "record_list", "metadata": "record_metadata", "read": "record_read"}


def compile_spec(spec: str) -> dict:
    """Compile only the documented literal grammar; never evaluate text or infer targets."""
    if type(spec) is not str or not 1 <= len(spec) <= 3000:
        raise ValueError("Invalid connector specification length")
    lines = spec.replace("\r\n", "\n").rstrip("\n").split("\n")
    if not 4 <= len(lines) <= 11 or "\r" in "\n".join(lines):
        raise ValueError("Use exactly connector, auth, tools, and 1-8 record lines")
    header = re.fullmatch(r"connector: ([a-z][a-z0-9_-]{2,39})", lines[0])
    if not header or lines[1] != "auth: none":
        raise ValueError("Use an exact connector ID and auth: none; credentials unsupported")
    tools = re.fullmatch(r"tools: ([a-z]+(?:, [a-z]+){0,2})", lines[2])
    if not tools:
        raise ValueError("Use tools: list, metadata, read (select a subset)")
    names = tools[1].split(", ")
    if len(names) != len(set(names)) or any(x not in _TOOL_ID for x in names):
        raise ValueError("Select unique supported read-only tools")
    records = []
    for line in lines[3:]:
        match = re.fullmatch(r"record ([a-z][a-z0-9_-]{0,31}): (.{1,256})", line)
        if not match:
            raise ValueError("Use record <id>: <literal text>; no additional directives")
        records.append({"id": match[1], "text": match[2]})
    if len(records) != len({x["id"] for x in records}):
        raise ValueError("Duplicate record ID")
    return {"connector_id": header[1], "server_profile": "local_records_v1", "records": records,
            "allowed_tools": [_TOOL_ID[x] for x in names], "generation_profile": PROFILE}
