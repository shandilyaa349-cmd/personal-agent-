"""Quarantined, reviewed arithmetic code generation. No arbitrary host commands."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


OPERATORS = {"add": "+", "subtract": "-", "multiply": "*"}
MAX_INT = 1000


def exact_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def integer(value):
    if type(value) is not int or abs(value) > MAX_INT:
        raise ValueError("Integer outside reviewed range")
    return value


def validate(program):
    if type(program) is not dict or set(program) != {"id", "steps", "tests"}:
        raise ValueError("Invalid exact schema")
    if type(program["id"]) is not str or not re.fullmatch(r"[a-z][a-z0-9_]{2,30}", program["id"]):
        raise ValueError("Invalid identifier")
    steps, tests = program["steps"], program["tests"]
    if type(steps) is not list or not 1 <= len(steps) <= 6:
        raise ValueError("Expected one to six bounded steps")
    if type(tests) is not list or not 2 <= len(tests) <= 8:
        raise ValueError("Expected two to eight independently specified fixtures")
    for step in steps:
        if type(step) is not dict or set(step) != {"op", "value"} or type(step["op"]) is not str or step["op"] not in OPERATORS:
            raise ValueError("Unsupported instruction")
        integer(step["value"])
    seen = set()
    for test in tests:
        if type(test) is not dict or set(test) != {"input", "expected"}:
            raise ValueError("Invalid fixture")
        x = integer(test["input"])
        if x in seen or type(test["expected"]) is not int or abs(test["expected"]) > 10**22:
            raise ValueError("Invalid or duplicate fixture")
        seen.add(x)
    return program


def source(program):
    validate(program)
    lines = ["def transform(value):"]
    for step in program["steps"]:
        lines.append("    value = value " + OPERATORS[step["op"]] + " (" + str(step["value"]) + ")")
    lines.append("    return value")
    return "\n".join(lines) + "\n"


def evaluate(program, x):
    x = integer(x)
    for step in validate(program)["steps"]:
        v = step["value"]
        if step["op"] == "add":
            x += v
        elif step["op"] == "subtract":
            x -= v
        else:
            x *= v
    return x


# Exact static test/build program. Its only user-influenced code is regenerated
# from the validated bounded integer grammar and compared byte-for-byte prior to
# compilation. No external command argument, user file path or import is accepted.
_CHILD = r"""
import sys,json,hashlib,os
req=json.loads(sys.stdin.buffer.read(4097))
p=req["program"]
assert set(p)=={"id","steps","tests"} and 1<=len(p["steps"])<=6
symbols={"add":"+","subtract":"-","multiply":"*"}
lines=["def transform(value):"]
for item in p["steps"]:
    assert set(item)=={"op","value"} and type(item["value"]) is int and abs(item["value"])<=1000
    lines.append("    value = value "+symbols[item["op"]]+" ("+str(item["value"])+")")
lines.append("    return value")
source="\n".join(lines)+"\n"
assert source==req["source"]
with open("module.py","rb") as f: assert f.read()==source.encode()
code=compile(source,"<reviewed-generated-module>","exec",dont_inherit=True)
ns={"__builtins__":{}}
exec(code,ns,ns)
def calculate(value):
    assert type(value) is int and abs(value)<=1000
    return ns["transform"](value)
results=[{"input":t["input"],"expected":t["expected"],"actual":calculate(t["input"])} for t in p["tests"]]
passed=all(t["expected"]==t["actual"] for t in results)
reply={"pid":os.getpid(),"source_sha256":hashlib.sha256(source.encode()).hexdigest(),"challenge":req["challenge"],"fixtures":results,"passed":passed,"actual":calculate(req["input"]) if req["input"] is not None else None}
print(json.dumps(reply))
sys.exit(0 if passed else 3)
"""


class Quarantine:
    """One local in-memory session, no ambient credentials or persistent grants."""
    def __init__(self):
        self.current = None
        self.pending = None
        self.registered = None

    def preview(self, program):
        program = json.loads(exact_json(validate(program)))
        generated = source(program)
        old = source(self.current) if self.current else ""
        review = {"program": program, "source": generated,
                  "source_sha256": digest(generated.encode()),
                  "diff": "".join(difflib.unified_diff(old.splitlines(True), generated.splitlines(True),
                                                       fromfile="previous/module.py", tofile="reviewed/module.py")),
                  "commands": ["fixed Python isolated build and fixtures"],
                  "permissions": {"network": False, "arbitrary_shell": False, "owner_files": False}}
        import secrets
        review["challenge"] = secrets.token_hex(16)
        review["review_sha256"] = digest(exact_json(review).encode())
        self.pending = (review, time.monotonic() + 180)
        return json.loads(exact_json(review))

    def _run(self, program, input_value=None):
        import secrets
        challenge = secrets.token_hex(16)
        src = source(program)
        request = exact_json({"program": program, "source": src, "challenge": challenge, "input": input_value}).encode()
        if len(request)>4096:
            raise ValueError("Request exceeds cap")
        environment = {k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","LANG","LC_ALL"}}
        executable = sys._base_executable if os.name == "nt" and sys.prefix != sys.base_prefix else sys.executable
        with tempfile.TemporaryDirectory(prefix="paos-reviewed-build-") as tmp:
            root = Path(tmp)
            file = root / "module.py"
            with file.open("xb") as handle:
                handle.write(src.encode())
            process = subprocess.Popen([executable, "-I", "-S", "-B", "-c", _CHILD], cwd=root,
                                       env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, shell=False, close_fds=True,
                                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            try:
                output, _ = process.communicate(request, timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=2)
                raise RuntimeError("Build worker timed out") from None
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=2)
            if process.returncode not in (0,3) or len(output)>4096:
                raise RuntimeError("Worker exit unverified")
            receipt = json.loads(output)
            expected = [{"input": t["input"], "expected": t["expected"], "actual": evaluate(program,t["input"])} for t in program["tests"]]
            passed = all(t["expected"]==t["actual"] for t in expected)
            if receipt != {"pid":process.pid, "source_sha256":digest(src.encode()), "challenge":challenge,
                           "fixtures":expected, "passed":passed,
                           "actual":evaluate(program,input_value) if input_value is not None else None}:
                raise RuntimeError("Worker receipt mismatch")
            if process.returncode != (0 if passed else 3) or file.read_bytes() != src.encode():
                raise RuntimeError("Build verification failed")
        return {**receipt, "exit_code":process.returncode, "stdout":output.decode(),
                "scratch_removed":not root.exists(), "independent_process":process.pid!=os.getpid()}

    def build(self, exact_review):
        pending, self.pending = self.pending, None
        if not pending or time.monotonic() >= pending[1]:
            raise ValueError("Exact review expired or unavailable")
        reviewed = pending[0]
        if exact_review != reviewed["review_sha256"]:
            raise ValueError("Exact review required")
        self.registered = None
        receipt = self._run(reviewed["program"])
        self.current = reviewed["program"]
        receipt["registered"] = False
        receipt["review_sha256"] = exact_review
        if receipt["passed"]:
            self.registered = (exact_review, reviewed["program"], False)
        return receipt

    def enable(self, exact_review):
        if not self.registered or self.registered[0] != exact_review or self.registered[2]:
            raise ValueError("Passing reviewed build required")
        self.registered = (*self.registered[:2], True)

    def run(self, exact_review, value):
        if not self.registered or self.registered[0]!=exact_review or not self.registered[2]:
            raise ValueError("Enable exact tested tool first")
        return self._run(self.registered[1], integer(value))

    def stop(self):
        self.current = self.pending = self.registered = None


def main():
    """Interactive terminal only: stdin JSON, exact review, then explicit enable/run."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    q=Quarantine()
    try:
        while True:
            print("Paste bounded program JSON, or 'stop':",flush=True)
            line=sys.stdin.readline(8193)
            if not line or line.strip()=="stop":
                q.stop()
                return 0
            if len(line)>8192:
                raise ValueError("Input too long")
            review=q.preview(json.loads(line))
            print(json.dumps(review,indent=2),flush=True)
            print("Enter exact review SHA256 to build/test:",flush=True)
            receipt=q.build(sys.stdin.readline(80).strip())
            print(json.dumps(receipt,indent=2),flush=True)
            if receipt["passed"]:
                print("Enter exact review SHA256 to enable, blank to decline:",flush=True)
                approval=sys.stdin.readline(80).strip()
                if approval:
                    q.enable(approval)
                    print("Enter one reviewed integer input:",flush=True)
                    print(json.dumps(q.run(approval,int(sys.stdin.readline(16))),indent=2),flush=True)
    except (ValueError,RuntimeError,OSError,KeyboardInterrupt):
        q.stop()
        print("Request refused or build failed; no active tool retained.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
