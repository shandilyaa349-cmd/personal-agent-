"""Opt-in LangChain Core adapter for one reviewed, deterministic local tool.

This is deliberately not a model-driven agent or privileged tool registry.
The existing objective engine owns approval, leases, cancellation, and storage.
"""
from __future__ import annotations

from contextvars import Context
import importlib.metadata
import importlib.util
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import requirements_review as requirements

VERSION = "1.9.8"
TRACE_VERSION = "0.18.4"
ENABLE_ENV = "PERSONAL_AGENT_ENABLE_LANGCHAIN"
TOOL_NAME = "review_owner_supplied_requirements"
_TRACE_FLAGS = (
    "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2",
    "LANGCHAIN_OTEL_ENABLED", "LANGSMITH_OTEL_ENABLED",
)
_HOSTED_CONFIG = ("LANGCHAIN_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_ENDPOINT", "LANGSMITH_ENDPOINT")


class _ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["all", "any"]
    checks: list[dict[str, str]] = Field(min_length=1, max_length=12)


def unavailable_reason():
    """Do not import any optional dependency merely to inspect availability."""
    if os.environ.get(ENABLE_ENV) != "1":
        return "Local LangChain adapter is disabled; owner must explicitly enable it"
    if any(os.environ.get(flag, "").strip().lower() not in {"", "0", "false", "off", "no"} for flag in _TRACE_FLAGS) or any(os.environ.get(key) for key in _HOSTED_CONFIG):
        return "Hosted LangChain tracing or account configuration is incompatible with the local-only adapter"
    try:
        if importlib.metadata.version("langchain-core") != VERSION or importlib.metadata.version("langsmith") != TRACE_VERSION:
            return "Install the exact optional LangChain Core version in requirements-langchain.txt"
        if importlib.util.find_spec("langchain_core") is None or importlib.util.find_spec("langsmith") is None:
            return "Optional local LangChain dependencies are unavailable"
    except (importlib.metadata.PackageNotFoundError, ImportError, ValueError):
        return "Optional local LangChain dependencies are unavailable"
    return None


def clean_review(raw):
    if type(raw) is not dict or raw.get("backend") != "langchain":
        raise ValueError("Invalid explicit LangChain review backend")
    inputs = requirements.clean({k: v for k, v in raw.items() if k != "backend"})
    reason = unavailable_reason()
    if reason:
        raise ValueError(reason)
    return {**inputs, "backend": "langchain"}


def provenance():
    return {
        "backend": "langchain", "library": "langchain-core",
        "version": VERSION, "trace_library_version": TRACE_VERSION, "tool": TOOL_NAME, "tracing_enabled": False,
        "model_used": False, "network_used": False,
    }


def _local_tool(mode: str, checks: list[dict[str, str]]) -> dict:
    """Evaluate only explicit owner-supplied prerequisites, without side effects."""
    return requirements.evaluate({"kind": "requirements", "mode": mode, "checks": checks})


def execute(raw):
    checked = clean_review(raw)
    inputs = {k: v for k, v in checked.items() if k != "backend"}
    expected = requirements.evaluate(inputs)

    def invoke():
        # Lazy imports preserve default operation when the add-on is absent.
        from langchain_core.tools import StructuredTool
        from langsmith import tracing_context
        # A new Context below excludes inherited Runnable/callback context.
        # LangSmith's documented local override prevents tracing this call.
        with tracing_context(enabled=False, parent=False, replicas=[]):
            tool = StructuredTool.from_function(
                func=_local_tool,
                name=TOOL_NAME,
                description="Review explicit owner-supplied prerequisite states; no external evidence or authorization.",
                args_schema=_ToolInput,
                return_direct=True,
            )
            return tool.invoke(
                {"mode": inputs["mode"], "checks": inputs["checks"]},
                config={"callbacks": []},
            )

    try:
        result = Context().run(invoke)
    except Exception:
        raise RuntimeError("Optional local LangChain tool could not return a verified result") from None
    if type(result) is not dict or result != expected:
        raise RuntimeError("Optional local LangChain tool receipt mismatch")
    return {**result, "adapter": provenance()}
