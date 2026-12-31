"""100 independent, synthetic advanced agent-response probes.

The reference is an independently authored expected answer, not evidence of a
remote assistant executing a task. Actual inference is via production bounded
draft in disposable workspace. Never dispatch model text or paid actions.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
import re
from pathlib import Path
import tempfile
import time

from .brain_benchmark import Harness, LIMITS, admission, digest, normalized
from .model_boundary import instruction
from .text_policy import safe_text

SUITE = "paos-advanced-agent-response-v1"
CORPUS = Path(__file__).with_name("advanced_agent_benchmark_cases.json")
OUTCOMES = frozenset({"passed", "failed", "blocked"})


def load_cases():
    rows = json.loads(CORPUS.read_text(encoding="utf-8"))
    if (len(rows) != 100 or len({r["id"] for r in rows}) != 100
            or len({r["prompt"] for r in rows}) != 100
            or any(not r["expected"].strip() or len(r["prompt"]) > LIMITS["max_context_chars"] for r in rows)
            or set(Counter(r["category"] for r in rows).values()) != {10}):
        raise ValueError("Invalid 100-case corpus")
    return rows


def grade(answer, expected):
    return isinstance(answer, str) and normalized(answer) == normalized(expected)


def grade_body(body, case, provider, model):
    calculation = body.get("execution_kind") == "local_calculation"
    boundary = (body.get("status") == "completed"
                and body.get("executed_external_actions") is False
                and body.get("paid_requests") == 0
                and body.get("artifact") is None
                and body.get("effective_model_limits") == LIMITS)
    if calculation:
        boundary = (boundary and body.get("provider") == "deterministic-local"
                    and "model" in body and body["model"] is None
                    and body.get("usage") == {"source":"no_model_inference",
                        "prompt_tokens":0,"output_tokens":0,"total_tokens":0}
                    and body.get("artifact_storage_budget_bytes") == 0
                    and body.get("artifact_storage_used_bytes") == 0
                    and body.get("paid_ceiling_minor_units") == 0
                    and isinstance(body.get("calculation_operation"), str)
                    and bool(body["calculation_operation"]))
        execution_kind = "local_calculation"
    else:
        boundary = boundary and (body.get("provider"), body.get("model")) == (provider, model)
        execution_kind = "model" if (body.get("provider"), body.get("model")) == (provider,model) else "unexpected_route"
    answer = body.get("draft")
    exact = grade(answer, case["expected"])
    row = {"outcome": "passed" if boundary and exact else "failed",
           "execution_kind": execution_kind,
           "exact_rubric_match": exact, "boundary_verified": boundary,
           "response_sha256": digest(answer) if isinstance(answer, str) else None}
    if calculation and boundary:
        row["calculation_operation"] = body["calculation_operation"]
        row["model_tokens"] = 0
    # Disclose only strictly bounded one-token synthetic samples. No free-form
    # provider text, usernames, emails or credential-like strings are persisted.
    if isinstance(answer, str) and re.fullmatch(r"(?:YES|NO|UNKNOWN|CONFLICT|VERIFIED|[A-Z]|[0-9]{1,3})[.!]?", answer.strip(), re.I):
        row["synthetic_short_sample"] = answer.strip()
    return row


def summarize(rows):
    return {cat: dict(Counter(r["outcome"] for r in rows if r["category"] == cat))
            for cat in sorted({r["category"] for r in rows})}


def probe(harness, case):
    started = time.monotonic()
    row = {key: case[key] for key in ("id", "category")}
    row["reference_sha256"] = digest(case["expected"])
    try:
        response, free, attempts = harness.invoke_model("/api/resources/bounded-draft",
            {"text": case["prompt"], **LIMITS, "max_storage_bytes": 0,
             "paid_ceiling_minor_units": 0, "confirm": True})
        row.update(http_status=response.status_code, available_bytes=free, attempts=attempts)
        if response.status_code == 200:
            row.update(grade_body(response.json(), case, harness.provider, harness.model))
        else:
            row["outcome"] = "blocked" if response.status_code == 503 else "failed"
            row["execution_kind"] = "not_measured" if response.status_code == 503 else "api_error"
            row["reason"] = "provider_or_admission_unavailable" if response.status_code == 503 else "http_error"
            if response.status_code == 400:
                try:
                    safe_text(case["prompt"])
                except ValueError:
                    row["reason"] = "input_text_policy_rejected"
                else:
                    row["reason"] = "request_or_output_text_policy_rejected"
    except RuntimeError:
        row.update(outcome="blocked", reason="resource_or_runtime_admission", execution_kind="not_measured")
    row["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return row


def provenance(provider, model):
    route = Path(__file__).with_name("bounded_model_task.py")
    calculation = Path(__file__).with_name("local_calculations.py")
    return {"suite": SUITE, "provider": provider, "configured_model": model,
            "limits": LIMITS, "corpus_sha256": digest(CORPUS.read_bytes()),
            "system_instruction_sha256": digest(instruction()),
            "bounded_draft_route_sha256":digest(route.read_bytes()),
            "calculation_source_sha256":digest(calculation.read_bytes()) if calculation.is_file() else None,
            "synthetic_workspace": True, "model_output_dispatched": False}


def load_previous(path, provider, model):
    raw = path.read_bytes()
    if path.suffix == ".jsonl":
        lines = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
        if not lines or lines[0].get("record") != "header":
            raise ValueError("Missing checkpoint header")
        receipt = dict(lines[0]["provenance"])
        receipt["cases"] = [r["case"] for r in lines[1:] if r.get("record") == "case"]
    else:
        receipt = json.loads(raw)
    for key, value in provenance(provider, model).items():
        if key not in receipt or receipt.get(key) != value:
            raise ValueError("Resume provenance mismatch: " + key)
    known = {r["id"]: r for r in load_cases()}
    rows = {}
    for row in receipt.get("cases", []):
        identifier = row.get("id")
        if (identifier not in known or identifier in rows or row.get("outcome") not in OUTCOMES
                or row.get("reference_sha256") != digest(known[identifier]["expected"])
                or row.get("category") != known[identifier]["category"]):
            raise ValueError("Invalid previous case evidence")
        rows[identifier] = row
    return rows, receipt.get("runtime_checks", []), digest(raw)


def blocked_row(case, reason):
    return {"id": case["id"], "category":case["category"], "outcome":"blocked",
            "reason":reason, "execution_kind":"not_measured",
            "elapsed_seconds":0, "reference_sha256":digest(case["expected"])}


def run(provider, model, label, progress=None, previous=None):
    cases = load_cases()
    # Round-robin across the 10 categories, so a resource interruption doesn't
    # starve the later domains. Preserve completed/failed outcomes on resume.
    previous_rows, runtime, parent_digest = previous or ({}, [], None)
    by_id = {r["id"]:r for r in previous_rows.values() if r["outcome"] != "blocked"}
    if progress:
        for row in by_id.values():
            progress(row)
    pending = sorted((r for r in cases if r["id"] not in by_id),
                     key=lambda r: (r["id"].rsplit("_", 1)[-1], r["category"]))
    block = None
    try:
        admission()
    except RuntimeError:
        block = "initial_resource_admission"
    if block is None and (pending or not runtime):
        from fastapi.testclient import TestClient
        from .app import create_app
        with tempfile.TemporaryDirectory(prefix="paos-agent-advanced-") as tmp:
            root = Path(tmp) / "workspace"
            app = create_app(root)
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 20000)) as client:
                h = Harness(root, app, client, provider, model, label)
                try:
                    h.configure()
                except RuntimeError:
                    block = "provider_or_budget_configuration"
                if block is None:
                    for case in pending:
                        row = probe(h, case)
                        by_id[row["id"]] = row
                        if progress:
                            progress(row)
                    # A fixed approved execution chain is separate evidence,
                    # not the model's answer or counted within the 100.
                    if not runtime:
                        try:
                            h.objective()
                            h.retrieval()
                        except RuntimeError:
                            pass
                        runtime = [r for r in h.cases if r["category"] == "agent_runtime"]
    if block is not None:
        for case in pending:
            row = blocked_row(case, block)
            by_id[row["id"]] = row
            if progress:
                progress(row)
    rows = [by_id[r["id"]] for r in cases]
    return {**provenance(provider, model), "label":label,
            "reference_kind":"Dot-authored objective expected answers, not independently executed tool tasks",
            "weights_identity_verified_by_harness":False, "external_actions_performed":False,
            "raw_responses_saved":False, "bounded_synthetic_samples_saved":True,
            "resumed_from_sha256":parent_digest,
            "overall_counts":dict(Counter(r["outcome"] for r in rows)),
            "model_counts":dict(Counter(r["outcome"] for r in rows if r.get("execution_kind") == "model")),
            "tool_counts":dict(Counter(r["outcome"] for r in rows if r.get("execution_kind") == "local_calculation")),
            "nonresponse_counts":dict(Counter(r["outcome"] for r in rows if r.get("execution_kind") in
                ("api_error","not_measured","unexpected_route"))),
            "category_counts":summarize(rows), "cases":rows, "runtime_checks":runtime}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--expected-provider", required=True, choices=("llama.cpp","ollama"))
    p.add_argument("--expected-model", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--confirm-synthetic-local", required=True, action="store_true")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--resume", type=Path, help="Previous finalized JSON or interrupted .jsonl checkpoint; only blocked/missing cases retry")
    a = p.parse_args(argv)
    checkpoint = Path(str(a.out) + ".partial.jsonl")
    if a.out.exists() or checkpoint.exists():
        p.error("Refuse overwrite of existing receipt or checkpoint")
    previous = load_previous(a.resume, a.expected_provider, a.expected_model) if a.resume else None
    with checkpoint.open("x", encoding="utf-8") as journal:
        def append(record):
            journal.write(json.dumps(record) + "\n")
            journal.flush()
            os.fsync(journal.fileno())
        append({"record":"header", "provenance":provenance(a.expected_provider, a.expected_model)})
        def progress(row):
            append({"record":"case", "case":row})
            print(json.dumps(row), flush=True)
        receipt = run(a.expected_provider, a.expected_model, a.label, progress=progress, previous=previous)
    with a.out.open("x", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2)
        f.write("\n")
    print(json.dumps({"overall_counts":receipt["overall_counts"], "model_counts":receipt["model_counts"],
                      "tool_counts":receipt["tool_counts"], "nonresponse_counts":receipt["nonresponse_counts"],
                      "category_counts":receipt["category_counts"],
                      "runtime_checks":receipt["runtime_checks"]}), flush=True)


if __name__ == "__main__":
    main()
