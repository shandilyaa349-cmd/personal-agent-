"""Actual fixed CLI commands against disposable, synthetic inputs only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from local_agent.reviewed_command import ReviewedCommand,MAX_OUTPUT,_interpreter

class ActualReviewedCommand(unittest.TestCase):
    def run_command(self,operation,text,expected=True):
        session=ReviewedCommand();review=session.preview({"operation":operation,"text":text})
        self.assertFalse(review["executed"]);self.assertEqual(review["input_sha256"],hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(review["executable_sha256"],_interpreter()[1]);self.assertFalse(review["source_execution"])
        result=session.run(review["review_sha256"],True)
        self.assertEqual(result["passed"],expected);self.assertTrue(result["independent_process"]);self.assertTrue(result["process_exited"])
        self.assertNotEqual(result["pid"],os.getpid());self.assertTrue(result["scratch_removed"]);self.assertFalse(result["source_executed"])
        self.assertEqual(result["input_sha256"],review["input_sha256"]);self.assertEqual(result["executable_sha256"],review["executable_sha256"])
        self.assertTrue(result["output_complete"]);self.assertIsNone(session.active_pid)
        with self.assertRaises(ValueError):session.run(review["review_sha256"],True)
        return result
    def test_actual_py_compile_never_executes_submitted_code(self):
        with tempfile.TemporaryDirectory(prefix="paos-command-acceptance-") as outside:
            sentinel=Path(outside)/"must-not-exist.txt"
            text="from pathlib import Path\nPath("+repr(str(sentinel))+ ").write_text('must not execute')\nraise RuntimeError('execution forbidden')\n"
            result=self.run_command("python.syntax",text)
            self.assertEqual(result["exit_code"],0);self.assertIn("syntax passed",result["stdout"]);self.assertEqual(result["stderr"],"")
            self.assertTrue(result["compiled_temporary"]["checked_hash_matches_input"]);self.assertFalse(result["compiled_temporary"]["retained"])
            self.assertGreater(result["compiled_temporary"]["bytes"],16);self.assertFalse(sentinel.exists())
    def test_actual_syntax_error_stderr_and_exit(self):
        result=self.run_command("python.syntax","def malformed(\n",False)
        self.assertEqual(result["state"],"failed");self.assertEqual(result["exit_code"],1)
        self.assertIn("SyntaxError",result["stderr"]);self.assertIsNone(result["compiled_temporary"])
        self.assertNotEqual(result["stderr_sha256"],hashlib.sha256(b"").hexdigest())
    def test_actual_json_tool_and_malformed_failure(self):
        text='{"inventory":[{"sku":"mango","qty":3}],"ready":true}'
        result=self.run_command("json.format",text)
        self.assertEqual(result["exit_code"],0);self.assertEqual(result["stdout"].replace("\r\n","\n"),json.dumps(json.loads(text),indent=4)+"\n")
        result=self.run_command("json.format",'{"broken":]',False)
        self.assertEqual(result["exit_code"],1);self.assertIn("Expecting value",result["stderr"]);self.assertEqual(result["state"],"failed")
    def test_exact_schema_expiry_replay_cancel_and_runtime_identity(self):
        s=ReviewedCommand();req={"operation":"python.syntax","text":"x=1\n"}
        for bad in ({**req,"file":"C:/"},{**req,"args":["-c"]},{**req,"operation":"shell"},{**req,"text":"x"*32769}):
            with self.assertRaises(ValueError):s.preview(bad)
        p=s.preview(req)
        with self.assertRaises(ValueError):s.run("0"*64,True)
        with self.assertRaises(ValueError):s.run(p["review_sha256"],True)
        p=s.preview(req)
        with self.assertRaises(ValueError):s.run(p["review_sha256"],False)
        with self.assertRaises(ValueError):s.run(p["review_sha256"],True)
        p=s.preview(req);path,_,size=_interpreter()
        with patch("local_agent.reviewed_command._interpreter",return_value=(path,"0"*64,size)):
            with self.assertRaises(ValueError):s.run(p["review_sha256"],True)
        c=[0.0];s=ReviewedCommand(clock=lambda:c[0]);p=s.preview(req);c[0]=121
        with self.assertRaises(ValueError):s.run(p["review_sha256"],True)
        p=s.preview(req);s.cancel()
        with self.assertRaises(ValueError):s.run(p["review_sha256"],True)
    def test_real_output_limit_and_owned_process_cleanup(self):
        s=ReviewedCommand();text="["*400+"0"+"]"*400
        p=s.preview({"operation":"json.format","text":text});r=s.run(p["review_sha256"],True)
        self.assertEqual(r["state"],"output_limit");self.assertFalse(r["passed"]);self.assertFalse(r["output_complete"])
        self.assertLessEqual(len(r["stdout"].encode()),MAX_OUTPUT);self.assertTrue(r["process_exited"]);self.assertTrue(r["scratch_removed"])
    def test_cancel_real_owned_child(self):
        s=ReviewedCommand();p=s.preview({"operation":"json.format","text":"["*200+"0"+"]"*200});result=[];errors=[]
        def run():
            try:result.append(s.run(p["review_sha256"],True))
            except Exception as e:errors.append(e)
        t=threading.Thread(target=run);t.start();deadline=time.monotonic()+5;pid=None
        while t.is_alive() and time.monotonic()<deadline:
            pid=s.active_pid
            if pid is not None:s.cancel();break
            time.sleep(.001)
        t.join(8);self.assertFalse(t.is_alive());self.assertNotEqual(pid,None);self.assertFalse(errors,errors)
        self.assertEqual(result[0]["pid"],pid);self.assertEqual(result[0]["state"],"cancelled")
        self.assertFalse(result[0]["passed"]);self.assertTrue(result[0]["process_exited"]);self.assertTrue(result[0]["scratch_removed"]);self.assertIsNone(s.active_pid)
        with self.assertRaises(ValueError):s.preview({"operation":"json.format","text":"{}"})
    def test_actual_terminal_entrypoint_review_then_command(self):
        root=str(Path(__file__).resolve().parents[2]);code="import sys,runpy;sys.path.insert(0,"+repr(root)+");runpy.run_module('local_agent.reviewed_command',run_name='__main__')"
        proc=subprocess.Popen([sys.executable,"-c",code],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
        try:
            self.assertIn("Paste one JSON",proc.stdout.readline())
            proc.stdin.write(json.dumps({"operation":"json.format","text":"{\"value\":42}"})+"\n");proc.stdin.flush()
            p=json.loads(proc.stdout.readline());self.assertFalse(p["executed"]);self.assertIn("Enter exact review",proc.stdout.readline())
            proc.stdin.write(p["review_sha256"]+"\n");proc.stdin.flush()
            out,err=proc.communicate(timeout=10);self.assertEqual(proc.returncode,0,err)
            r=json.loads(out);self.assertEqual(json.loads(r["stdout"]),{"value":42});self.assertEqual(r["exit_code"],0);self.assertTrue(r["scratch_removed"])
        finally:
            if proc.poll() is None:proc.kill();proc.communicate(timeout=3)
