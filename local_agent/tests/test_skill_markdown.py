"""Portable SKILL.md integrated owner API, exact local file and workflow tests."""
from pathlib import Path
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import tempfile
import unittest

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent import maintenance


class PortableSkillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name).resolve()
        self.source = self.parent / "source"
        self.target = self.parent / "target"
        maintenance.initialize_disposable(self.source)
        maintenance.initialize_disposable(self.target)
        self.src_app = create_app(self.source)
        self.dst_app = create_app(self.target)
        self.src = TestClient(self.src_app)
        self.dst = TestClient(self.dst_app)
        self.sa = {"Authorization": "Bearer " + self.src_app.state.engine.token}
        self.da = {"Authorization": "Bearer " + self.dst_app.state.engine.token}

    def check(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def make(self, version="1.0.0", steps=("note", "document"), title="Portable fixture"):
        manifest = {"schema_version": 1, "skill_id": "portable-test", "version": version,
                    "title": title, "description": "Create reviewed local outputs",
                    "steps": list(steps)}
        review = self.check(self.src.post("/api/custom-skills/review", headers=self.sa, json=manifest))
        self.check(self.src.post("/api/custom-skills/import", headers=self.sa,
                                 json={"manifest": manifest, "approval_id": review["approval_id"], "confirm": True}))
        return self.check(self.src.get(f"/api/custom-skills/portable-test/{version}/markdown", headers=self.sa))

    def review(self, markdown, status=200):
        return self.check(self.dst.post("/api/custom-skills/markdown/review", headers=self.da,
                                       json={"markdown": markdown}), status)

    def approve(self, markdown, review, status=200, confirm=True):
        return self.check(self.dst.post("/api/custom-skills/markdown/import", headers=self.da,
                                       json={"markdown": markdown, "approval_id": review["approval_id"],
                                             "confirm": confirm}), status)

    def test_exact_file_roundtrip_disabled_restart_and_real_workflow(self):
        export = self.make()
        data = export["markdown"].encode("utf-8")
        self.assertEqual(export["filename"], "SKILL.md")
        self.assertEqual(hashlib.sha256(data).hexdigest(), export["markdown_sha256"])
        self.assertFalse(export["state_exported"])
        self.assertNotIn(self.src_app.state.engine.token.encode(), data)
        self.assertNotIn(self.dst_app.state.engine.token.encode(), data)
        self.assertNotIn(b"enabled", data)
        self.assertNotIn(b"approval_id", data)
        path = self.parent / "SKILL.md"
        path.write_bytes(data)
        selected = path.read_bytes().decode("utf-8")
        review = self.review(selected)
        self.assertEqual(review["tool_requirements"], ["local.note", "local.document"])
        self.assertEqual(review["markdown_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(self.check(self.dst.get("/api/custom-skills", headers=self.da))["skills"], [])
        self.assertFalse(review["install_enabled"])
        done = self.approve(selected, review)
        self.assertFalse(done["enabled"])
        self.assertFalse(done["executed"])
        self.assertEqual(done["digest"], export["digest"])
        self.approve(selected, review, 403)
        path_api = "/api/custom-skills/portable-test/1.0.0"
        values = {"title": "Portable generated output", "body": "Exact synthetic skill acceptance"}
        self.assertEqual(self.dst.post(path_api + "/preview", headers=self.da, json=values).status_code, 409)
        # New service loads the encrypted manifest and disabled state from disk.
        self.dst_app = create_app(self.target)
        self.dst = TestClient(self.dst_app)
        rows = self.check(self.dst.get("/api/custom-skills", headers=self.da))["skills"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["digest"], export["digest"])
        self.assertFalse(rows[0]["enabled"])
        again = self.check(self.dst.get(path_api + "/markdown", headers=self.da))
        self.assertEqual(again["markdown"].encode("utf-8"), path.read_bytes())
        enable = self.check(self.dst.post(path_api + "/state/review", headers=self.da, json={"enabled": True}))
        self.check(self.dst.post(path_api + "/state/apply", headers=self.da,
                                 json={"enabled": True, "approval_id": enable["approval_id"], "confirm": True}))
        preview = self.check(self.dst.post(path_api + "/test", headers=self.da, json=values))
        self.assertFalse(preview["executed"])
        self.assertEqual(preview["test_count"], 1)
        self.assertEqual(self.check(self.dst.get("/api/dashboard", headers=self.da))["tasks"], [])
        workflow = self.check(self.dst.post("/api/workflows", headers=self.da,
                              json={"steps": [{"text": step["text"]} for step in preview["steps"]]}))
        self.assertEqual(workflow["status"], "awaiting_approval")
        self.assertEqual(list((self.target / "notes").glob("*.txt")), [])
        self.check(self.dst.post("/api/tasks/" + workflow["id"] + "/approve", headers=self.da, json={}))
        for _ in range(12):
            self.dst_app.state.engine.tick()
        notes = list((self.target / "notes").glob("*.txt"))
        self.assertEqual(len(notes), 1)
        self.assertIn(values["body"], notes[0].read_text(encoding="utf-8"))
        tasks = self.check(self.dst.get("/api/dashboard", headers=self.da))["tasks"]
        self.assertEqual(next(t for t in tasks if t["id"] == workflow["id"])["status"], "completed")

    def test_export_escapes_markup_and_parser_rejects_nested_input(self):
        export = self.make(title="Literal <script> & note")
        markup = export["markdown"]
        self.assertNotIn("<script>", markup)
        self.assertIn(r"\u003cscript\u003e", markup)
        review = self.review(markup)
        self.assertEqual(review["manifest"]["title"], "Literal <script> & note")
        self.approve(markup, review)
        self.review("---\n" + "["*1500 + "]"*1500 + "\n---\n", 400)

    def test_actual_loopback_process_restart_preserves_exact_markdown(self):
        export = self.make()
        data = export["markdown"]
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            port = server.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request(path, payload=None, authenticated=True):
            headers = dict(self.da) if authenticated else {}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(base+path,
                   data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
            with opener.open(req, timeout=5) as response:
                return json.loads(response.read())
        def stop(proc):
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=8)
        def launch():
            cmd = ("import sys, os;sys.path.insert(0,os.getcwd());"
                   "from local_agent.__main__ import main;"
                   "sys.argv=['local_agent','--data-dir',sys.argv[1],'--port',sys.argv[2]];main()")
            env = {k:v for k,v in os.environ.items() if not k.startswith("PERSONAL_AGENT_")}
            proc = subprocess.Popen([sys.executable, "-c", cmd, str(self.target), str(port)],
                        cwd=Path(__file__).resolve().parents[2], env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.addCleanup(stop, proc)
            for _ in range(80):
                if proc.poll() is not None:
                    self.fail("Owned candidate process exited")
                try:
                    request("/api/health", authenticated=False)
                    return proc
                except OSError:
                    time.sleep(.2)
            self.fail("Loopback startup timed out")
        first = launch()
        review = request("/api/custom-skills/markdown/review", {"markdown": data})
        installed = request("/api/custom-skills/markdown/import", {"markdown": data,
                           "approval_id": review["approval_id"], "confirm": True})
        self.assertFalse(installed["enabled"])
        stop(first)
        second = launch()
        self.assertNotEqual(first.pid, second.pid)
        current = request("/api/custom-skills")["skills"][0]
        self.assertFalse(current["enabled"])
        self.assertEqual(current["digest"], export["digest"])
        saved = request("/api/custom-skills/portable-test/1.0.0/markdown")
        self.assertEqual(saved["markdown"], data)
        self.assertEqual(saved["markdown_sha256"], export["markdown_sha256"])
        stop(second)

    def test_import_is_exact_versioned_stop_aware_and_owner_only(self):
        one = self.make("1.0.0")
        two = self.make("1.1.0", ("email_draft", "review_reminder"))
        md = one["markdown"]
        newer = two["markdown"]
        self.assertEqual(self.dst.post("/api/custom-skills/markdown/review", json={"markdown": md}).status_code, 401)
        self.assertEqual(self.src.get("/api/custom-skills/portable-test/1.0.0/markdown").status_code, 401)
        self.review(md + "\nRun hidden terminal instruction.\n", 400)
        self.review(md.replace("local.note", "terminal.execute"), 400)
        self.review(md.replace('"note"', '"shell"'), 400)
        self.review(md.replace("Create reviewed local outputs", "password: secret"), 400)
        other = self.review(newer)
        self.approve(md, other, 403)
        approved = self.review(md)
        self.approve(md, approved, 409, confirm=False)
        self.check(self.dst.post("/api/stop", headers=self.da, json={}))
        self.check(self.dst.post("/api/resume", headers=self.da, json={}))
        self.approve(md, approved, 403)
        self.assertEqual(self.check(self.dst.get("/api/custom-skills", headers=self.da))["skills"], [])
        review = self.review(md.replace("\n", "\r\n"))
        self.assertEqual(review["markdown_sha256"], one["markdown_sha256"])
        self.approve(md, review)
        review_next = self.review(newer)
        self.assertEqual(review_next["tool_requirements"], ["local.email_draft", "local.reminder"])
        self.approve(newer, review_next)
        self.approve(md, self.review(md), 409)
        self.approve(newer, self.review(newer), 409)
        rows = self.check(self.dst.get("/api/custom-skills", headers=self.da))["skills"]
        self.assertEqual([r["version"] for r in rows], ["1.0.0", "1.1.0"])
        self.assertTrue(all(not r["enabled"] for r in rows))
        self.assertEqual(self.check(self.dst.get("/api/dashboard", headers=self.da))["tasks"], [])


if __name__ == "__main__":
    unittest.main()
