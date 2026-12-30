"""Admission fixtures are synthetic; child execution and SQLite persistence are real."""
import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.resource_policy import ResourcePolicy,ResourceDeferred,MIB,owner_profile
from local_agent.specialists import Specialists

class FullPowerTests(unittest.TestCase):
    def test_low_two_workers_exclusive_model(self):
        p=ResourcePolicy(lambda:{"available_bytes":900*MIB},profile="full_power")
        self.assertTrue(p.snapshot()["isolated_worker_allowed"])
        a,b=p.try_worker(),p.try_worker()
        self.assertIsNotNone(a);self.assertIsNotNone(b);self.assertIsNone(p.try_worker())
        with self.assertRaises(ResourceDeferred):p.try_model()
        p.release(a)
        with self.assertRaises(ResourceDeferred):p.try_model()
        p.release(b);model=p.try_model()
        self.assertIsNone(p.try_worker());p.release(model)
        self.assertEqual(p.snapshot()["worker_active"],0)
    def test_hard_floor_unknown_no_new_child_or_model(self):
        for value in (None,0,511*MIB,True):
            p=ResourcePolicy(lambda:{"available_bytes":value},profile="full_power")
            self.assertFalse(p.snapshot()["isolated_worker_allowed"])
            with self.assertRaises(ResourceDeferred):p.try_model()
            a=p.try_worker();self.assertIsNotNone(a);self.assertIsNone(p.try_worker());p.release(a)
    def test_drop_and_profile_change_do_not_kill_admitted_work(self):
        value=[900*MIB];clock=[0.]
        p=ResourcePolicy(lambda:{"available_bytes":value[0]},lambda:clock[0],profile="full_power")
        a,b=p.try_worker(),p.try_worker()
        value[0]=256*MIB;clock[0]=2.
        self.assertEqual(p.snapshot()["worker_active"],2);self.assertFalse(p.snapshot()["isolated_worker_allowed"])
        self.assertIsNone(p.try_worker())
        p.set_profile("balanced")
        self.assertEqual(p.snapshot()["worker_active"],2)
        p.release(a);p.release(b);self.assertEqual(p.snapshot()["worker_active"],0)
    def test_balanced_default_and_launch_seed(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"full_power"}):
            e=Engine(Path(d))
            self.assertEqual(owner_profile(e),"full_power")
            with patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"balanced"}):
                self.assertEqual(owner_profile(Engine(Path(d))),"full_power")
        with self.assertRaises(ValueError):ResourcePolicy(profile="unsafe")
    def test_profile_auth_confirm_persist_restart_and_real_child(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"balanced"}),patch("local_agent.resource_report.system_memory",return_value={"available_bytes":900*MIB,"source":"low admission fixture"}):
            root=Path(d);app=create_app(root)
            with TestClient(app) as c:
                r="/api/resources/profile"
                self.assertEqual(c.get(r).status_code,401)
                request={"profile":"full_power","confirm":True}
                self.assertEqual(c.put(r,json=request).status_code,401)
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                self.assertEqual(c.get(r).json()["profile"],"balanced")
                self.assertEqual(c.put(r,json={**request,"confirm":False}).status_code,400)
                self.assertEqual(c.put(r,json={**request,"confirm":"true"}).status_code,400)
                self.assertEqual(c.put(r,json={**request,"profile":"unsafe"}).status_code,400)
                self.assertEqual(c.put(r,json=request,headers={"Origin":"https://evil.invalid"}).status_code,403)
                job=c.post("/api/specialists/jobs",json={"role":"checklist_builder","items":["Actual child process"],"execution_mode":"isolated_process"}).json()
                time.sleep(1)
                self.assertEqual(c.get("/api/specialists/jobs/"+job["id"]).json()["runs"],[])
                self.assertEqual(c.put(r,json=request).json()["worker_limit"],2)
                until=time.monotonic()+12
                result=None
                while time.monotonic()<until:
                    runs=c.get("/api/specialists/jobs/"+job["id"]).json()["runs"]
                    if runs and runs[0]["state"]=="completed":result=runs[0];break
                    time.sleep(.1)
                self.assertIsNotNone(result)
                receipt=result["result"]["worker_receipt"]
                self.assertTrue(receipt["independent_process"]);self.assertTrue(receipt["exact_readback"])
                self.assertNotEqual(receipt["pid"],os.getpid());self.assertEqual(receipt["exit_code"],0)
                self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertTrue(app.state.engine.stopped())
            app=create_app(root)
            with TestClient(app) as c:
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                self.assertEqual(c.get(r).json()["profile"],"full_power")
                self.assertTrue(app.state.engine.stopped())
                self.assertEqual(len(c.get("/api/specialists/jobs/"+job["id"]).json()["runs"]),1)
                self.assertEqual(c.put(r,json={"profile":"balanced","confirm":True}).json()["profile"],"balanced")
                self.assertTrue(app.state.engine.stopped())
            self.assertEqual(owner_profile(Engine(root)),"balanced")
    def test_critical_before_child_launch_requeues_same_occurrence(self):
        with tempfile.TemporaryDirectory() as d:
            value=[900*MIB];clock=[0.]
            p=ResourcePolicy(lambda:{"available_bytes":value[0]},lambda:clock[0],profile="full_power")
            w=Specialists(Engine(Path(d)),p)
            try:
                job=w.create("checklist_builder",["Verify deferred child"],None,0,None,1,None,"isolated_process")
                original=w.isolated_worker._start
                def drop(*args):
                    value[0]=256*MIB;clock[0]=2.
                    return original(*args)
                with patch.object(w.isolated_worker,"_start",side_effect=drop),patch("local_agent.isolated_worker.subprocess.Popen") as spawn:
                    w.tick()
                    for f in list(w.futures):f.result(timeout=20)
                    spawn.assert_not_called()
                row=w.get(job["id"])["runs"][0]
                self.assertTrue(row["lease_expired"]);self.assertIsNone(row["result"])
                value[0]=900*MIB;clock[0]=4.;w.tick()
                for f in list(w.futures):f.result(timeout=20)
                rows=w.get(job["id"])["runs"];self.assertEqual(len(rows),1);self.assertEqual(rows[0]["id"],row["id"]);self.assertEqual(rows[0]["state"],"completed")
                self.assertTrue(rows[0]["result"]["worker_receipt"]["exact_readback"])
                self.assertEqual(p.snapshot()["worker_active"],0)
            finally:w.close()
    def test_backup_restore_does_not_replay_full_power_opt_in(self):
        from local_agent import backup as b,maintenance as m
        from local_agent.resource_policy import save_owner_profile
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"balanced"}):
            parent=Path(d).resolve();root=parent/"src";m.initialize_disposable(root)
            engine=Engine(root);save_owner_profile(engine,ResourcePolicy(profile="balanced"),"full_power")
            path=parent/"backup.paos";phrase="synthetic-passphrase-only"
            receipt=b.create_backup(root,path,passphrase=phrase)
            restore=parent/"restore";b.restore_backup(path,receipt["sha256"],restore,passphrase=phrase)
            self.assertEqual(owner_profile(Engine(restore)),"balanced")
            self.assertEqual(owner_profile(engine),"full_power")
    def test_preview_launcher_only_forwards_valid_explicit_profile(self):
        from desktop.preview_launch import environment
        with patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"full_power","PERSONAL_AGENT_UNRELATED_SECRET":"synthetic"}):
            e=environment();self.assertEqual(e["PERSONAL_AGENT_RESOURCE_PROFILE"],"full_power");self.assertNotIn("PERSONAL_AGENT_UNRELATED_SECRET",e)
        with patch.dict(os.environ,{"PERSONAL_AGENT_RESOURCE_PROFILE":"unsafe"}):
            with self.assertRaises(RuntimeError):environment()
if __name__=="__main__":unittest.main()
