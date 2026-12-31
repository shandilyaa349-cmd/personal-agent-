import os
import unittest
from unittest.mock import patch
from local_agent.reviewed_codegen import Quarantine

def program(value=3):
    return {"id":"invoice_math","steps":[{"op":"add","value":value},{"op":"multiply","value":2}],
            "tests":[{"input":2,"expected":10},{"input":-2,"expected":2}]}

class ActualReviewedCodegen(unittest.TestCase):
    def test_review_fail_fix_register_and_execute(self):
        q=Quarantine()
        draft=q.preview(program(2))
        x=q.build(draft["review_sha256"])
        self.assertEqual(x["exit_code"],3)
        self.assertFalse(x["passed"])
        self.assertFalse(x["registered"])
        self.assertNotEqual(x["pid"],os.getpid())
        self.assertTrue(x["scratch_removed"])
        with self.assertRaises(ValueError):q.enable(draft["review_sha256"])
        fix=q.preview(program())
        self.assertIn("-    value = value + (2)",fix["diff"])
        self.assertIn("+    value = value + (3)",fix["diff"])
        x=q.build(fix["review_sha256"])
        self.assertTrue(x["passed"])
        self.assertEqual(x["exit_code"],0)
        self.assertTrue(x["independent_process"])
        with self.assertRaises(ValueError):q.run(fix["review_sha256"],5)
        q.enable(fix["review_sha256"])
        x=q.run(fix["review_sha256"],5)
        self.assertEqual(x["actual"],16)
        self.assertTrue(x["scratch_removed"])
        q.stop()
        with self.assertRaises(ValueError):q.run(fix["review_sha256"],5)

    def test_expired_review(self):
        q=Quarantine()
        draft=q.preview(program())
        with patch("local_agent.reviewed_codegen.time.monotonic",return_value=10**20):
            with self.assertRaises(ValueError):q.build(draft["review_sha256"])
        with self.assertRaises(ValueError):q.build(draft["review_sha256"])

    def test_wrong_replay_schema_and_out_of_bounds(self):
        q=Quarantine()
        draft=q.preview(program())
        with self.assertRaises(ValueError):q.build("wrong")
        with self.assertRaises(ValueError):q.build(draft["review_sha256"])
        p=program()
        p["steps"][0]["op"]="__import__"
        with self.assertRaises(ValueError):q.preview(p)
        p=program()
        p["path"]="C:/"
        with self.assertRaises(ValueError):q.preview(p)
        p=program()
        p["steps"][0]["value"]=1001
        with self.assertRaises(ValueError):q.preview(p)
        draft=q.preview(program())
        q.stop()
        with self.assertRaises(ValueError):q.build(draft["review_sha256"])
import subprocess
from pathlib import Path
import sys
import json
import re

class ActualTerminalCodegen(unittest.TestCase):
    def test_real_cli_process_approval(self):
        # Embedded Windows Python ignores CWD/PYTHONPATH; explicitly exercise exact checkout source.
        root=str(Path(__file__).resolve().parents[2])
        code='import sys,runpy;sys.path.insert(0,'+repr(root)+");runpy.run_module('local_agent.reviewed_codegen',run_name='__main__')"
        p=subprocess.Popen([sys.executable,"-c",code],cwd=root,stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
        try:
            self.assertIn("Paste bounded program",p.stdout.readline())
            p.stdin.write(json.dumps(program())+"\n");p.stdin.flush()
            lines=[]
            while True:
                line=p.stdout.readline()
                self.assertTrue(line)
                if line.startswith("Enter exact review"):break
                lines.append(line)
            review=json.loads("".join(lines))
            self.assertIn("def transform",review["source"])
            p.stdin.write(review["review_sha256"]+"\n");p.stdin.flush()
            lines=[]
            while True:
                line=p.stdout.readline()
                self.assertTrue(line)
                if line.startswith("Enter exact review"):break
                lines.append(line)
            receipt=json.loads("".join(lines))
            self.assertTrue(receipt["passed"])
            p.stdin.write(review["review_sha256"]+"\n");p.stdin.flush()
            self.assertIn("Enter one reviewed integer",p.stdout.readline())
            p.stdin.write("5\n");p.stdin.flush()
            lines=[]
            while True:
                line=p.stdout.readline()
                self.assertTrue(line)
                if line.startswith("Paste bounded program"):break
                lines.append(line)
            self.assertEqual(json.loads("".join(lines))["actual"],16)
            p.stdin.write("stop\n");p.stdin.flush()
            self.assertEqual(p.wait(timeout=4),0)
        finally:
            if p.poll() is None:p.kill()
            p.communicate(timeout=4)
