"""Deterministic prerequisite review of explicit owner-supplied assertions.

No model, external facts, or authorization are inferred. A completed review
can conclude unknown or not_met; neither is an error in the evaluation.
"""
from __future__ import annotations

import hashlib
import json

from .text_policy import safe_text

STATES = {"met", "not_met", "unknown"}
PREDICATES = {"requirements_" + state for state in STATES}


def clean(raw):
    if type(raw) is not dict or set(raw) != {"kind", "mode", "checks"} or raw["kind"] != "requirements" or raw["mode"] not in ("all", "any"):
        raise ValueError("Use an explicit all/any prerequisite review")
    checks = raw["checks"]
    if type(checks) is not list or not 1 <= len(checks) <= 12:
        raise ValueError("Supply one to twelve prerequisite statements")
    normalized = []
    names = set()
    for item in checks:
        if type(item) is not dict or set(item) not in ({"name", "state"}, {"name", "state", "evidence"}):
            raise ValueError("Prerequisite needs name, state, and optional owner evidence")
        label, state = item["name"], item["state"]
        if type(label) is not str or type(state) is not str or state not in STATES:
            raise ValueError("Prerequisite state must be met, not_met or unknown")
        label = safe_text(label)
        if len(label) > 60 or "\n" in label or "\t" in label or label.casefold() in names:
            raise ValueError("Prerequisite names must be unique, short single-line text")
        names.add(label.casefold())
        checked = {"name": label, "state": state}
        if "evidence" in item:
            evidence = item["evidence"]
            if type(evidence) is not str:
                raise ValueError("Owner evidence must be bounded text")
            evidence = safe_text(evidence)
            if len(evidence) > 160 or "\n" in evidence or "\t" in evidence:
                raise ValueError("Owner evidence must be short single-line text")
            checked["evidence"] = evidence
        normalized.append(checked)
    return {"kind": "requirements", "mode": raw["mode"], "checks": normalized}


def parse_command(payload):
    parts = [part.strip() for part in payload.split("|")]
    if len(parts) < 2:
        raise ValueError("Use all|name=met|name=unknown or any|name=not_met")
    checks = []
    for value in parts[1:]:
        if value.count("=") != 1:
            raise ValueError("Use an explicit named prerequisite and state")
        name, state = map(str.strip, value.split("=", 1))
        checks.append({"name": name, "state": state.lower()})
    return clean({"kind": "requirements", "mode": parts[0].lower(), "checks": checks})


def evaluate(raw):
    inputs = clean(raw)
    counts = {state: sum(check["state"] == state for check in inputs["checks"]) for state in sorted(STATES)}
    if inputs["mode"] == "all":
        decision = "not_met" if counts["not_met"] else "unknown" if counts["unknown"] else "met"
    else:
        decision = "met" if counts["met"] else "unknown" if counts["unknown"] else "not_met"
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    return {
        "status": "reviewed_requirements", "mode": inputs["mode"], "decision": decision,
        "checks": inputs["checks"], "counts": counts, "input_sha256": digest,
        "basis": "owner_supplied_assertions", "claims_verified": False,
        "authorization_granted": False, "external_actions": False,
        "note": "Prerequisites evaluated from owner-supplied states; underlying claims are not independently verified and no authorization was granted.",
    }


def observe(prior, predicate):
    """Validate exact deterministic receipt before a local-only branch."""
    if predicate not in PREDICATES or type(prior) is not dict:
        raise ValueError("Unexpected prerequisite predicate")
    try:
        expected = evaluate({"kind": "requirements", "mode": prior["mode"], "checks": prior["checks"]})
    except (ValueError, TypeError, KeyError):
        raise ValueError("Invalid prerequisite receipt") from None
    candidate = prior
    if "adapter" in prior:
        # Optional adapter provenance is validated; the native decision and
        # owner-assertion boundary are still recomputed independently.
        from .langchain_local import provenance
        if prior["adapter"] != provenance():
            raise ValueError("Invalid prerequisite adapter receipt")
        candidate = {k: v for k, v in prior.items() if k != "adapter"}
    if candidate != expected:
        raise ValueError("Invalid prerequisite receipt")
    return prior["decision"] == predicate[len("requirements_"):], {"observed_decision": prior["decision"]}
