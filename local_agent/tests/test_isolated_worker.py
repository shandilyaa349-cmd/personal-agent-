import hashlib,json,os,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.specialists import Specialists

class IndependentWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name).resolve()
        # Admission fixture only; the child processes and all receipts below
        # are actual. This avoids treating busy CI host RAM as a test failure.
        resource=patch('local_agent.resource_report.system_memory',return_value={'available_bytes':5*1024**3,'source':'synthetic balanced admission sample'})
        resource.start();self.addCleanup(resource.stop)
    def finish(self,worker):
        for f in list(worker.futures):f.result(timeout=25)
    def test_real_child_api_roles_receipts_idempotency(self):
        app=create_app(self.root);base='/api/specialists/jobs'
        with TestClient(app) as c:
            req={'role':'checklist_builder','items':['Synthetic review','Check evidence'],'execution_mode':'isolated_process','idempotency_key':'independent-synthetic'}
            self.assertEqual(c.post(base,json=req).status_code,401);c.headers['Authorization']='Bearer '+app.state.engine.token
            self.assertEqual(c.post(base,json={**req,'execution_mode':'arbitrary_host'}).status_code,400)
            r=c.post(base,json=req);self.assertEqual(r.status_code,200,r.text);job=r.json();self.assertEqual(c.post(base,json=req).json()['id'],job['id'])
            self.assertEqual(c.post(base,json={**req,'execution_mode':'in_process'}).status_code,400)
            document=c.post('/api/task',json={'text':'Document: Synthetic\nFixture only'}).json();a=c.post(base,json={'role':'artifact_verifier','artifact_id':document['id'],'execution_mode':'isolated_process'});self.assertEqual(a.status_code,200,a.text)
            def wait(jid):
                deadline=time.monotonic()+25
                while time.monotonic()<deadline:
                    rows=c.get(base+'/'+jid).json()['runs']
                    if rows and rows[0]['state']!='running':return rows[0]
                    time.sleep(.1)
                self.fail('Worker did not complete')
            for job_id in (job['id'],a.json()['id']):
                result=wait(job_id);self.assertEqual(result['state'],'completed',result)
                receipt=result['result']['worker_receipt'];self.assertTrue(receipt['independent_process']);self.assertTrue(receipt['exact_readback']);self.assertNotEqual(receipt['pid'],os.getpid());self.assertEqual(receipt['exit_code'],0)
                self.assertEqual(result['result']['execution_mode'],'isolated_process')
            result=wait(a.json()['id'])['result'];raw=app.state.engine.artifact_download(document['id'])[0];self.assertEqual(result['sha256'],hashlib.sha256(raw).hexdigest())
            self.assertEqual(wait(job['id'])['result']['checklist'][1]['item'],'Check evidence')
    def test_real_owned_child_crash_retries_once_and_no_duplicate(self):
        engine=Engine(self.root);w=Specialists(engine);self.addCleanup(w.close);job=w.create('checklist_builder',['Retry synthetic'],None,0,None,1,None,'isolated_process');original=w.isolated_worker._start;children=[]
        def start(*args):
            proc=original(*args);children.append(proc)
            if len(children)==1:proc.kill();proc.wait(timeout=4)
            return proc
        with patch.object(w.isolated_worker,'_start',side_effect=start):w.tick();self.finish(w)
        rows=w.get(job['id'])['runs'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'completed',rows);self.assertEqual(rows[0]['result']['worker_receipt']['attempts_this_lease'],2);self.assertEqual(len(children),2);self.assertTrue(all(p.poll() is not None for p in children));self.assertEqual(w.isolated_worker.children,{})
    def test_owned_child_stop_even_if_response_delayed(self):
        engine=Engine(self.root);w=Specialists(engine);self.addCleanup(w.close);job=w.create('checklist_builder',['Stop synthetic'],None,0,None,1,None,'isolated_process');original=w.isolated_worker._start;started=threading.Event();release=threading.Event();children=[]
        def start(*args):
            proc=original(*args);children.append(proc);started.set();release.wait(8);return proc
        with patch.object(w.isolated_worker,'_start',side_effect=start):
            w.tick()
            try:
                self.assertTrue(started.wait(8));engine.set_stop(True);w.stop_running();self.assertIsNotNone(children[0].poll());engine.set_stop(False)
            finally:release.set()
            self.finish(w)
        rows=w.get(job['id'])['runs'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'cancelled');self.assertIsNone(rows[0]['result']);self.assertEqual(w.isolated_worker.children,{})
    def test_real_crashed_claim_process_recovered_same_occurrence(self):
        engine=Engine(self.root);w=Specialists(engine);self.addCleanup(w.close);job=w.create('checklist_builder',['Recovered synthetic'],None,0,None,1,None,'isolated_process');w.close()
        # Actual separate process obtains a durable lease then terminates before
        # computing. Advance only the synthetic lease timestamp to avoid 30s wait.
        code='import os,sys;sys.path.insert(0,os.getcwd());from pathlib import Path;from local_agent.engine import Engine;from local_agent.specialists import Specialists;w=Specialists(Engine(Path(sys.argv[1])));r=w._claim();print(r[0],flush=True);os._exit(7)'
        result=subprocess.run([sys.executable,'-c',code,str(self.root)],cwd=Path(__file__).resolve().parents[2],capture_output=True,timeout=15)
        self.assertEqual(result.returncode,7,result.stderr.decode(errors='replace'));rid=result.stdout.decode().strip();self.assertRegex(rid,'^[0-9a-f]{32}$')
        with engine.tx() as c:c.execute("UPDATE specialist_runs SET lease_until=0 WHERE id=?",(rid,))
        fresh=Specialists(Engine(self.root));self.addCleanup(fresh.close);fresh.tick();self.finish(fresh)
        rows=fresh.get(job['id'])['runs'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['id'],rid);self.assertEqual(rows[0]['state'],'completed',rows);self.assertTrue(rows[0]['result']['worker_receipt']['independent_process'])
    def test_low_resources_defer_only_isolated_job(self):
        policy=Mock();policy.snapshot.return_value={'available_bytes':1024**3,'tier':'low'}
        w=Specialists(Engine(self.root),policy=policy);self.addCleanup(w.close)
        a=w.create('checklist_builder',['Deferred'],None,0,None,1,None,'isolated_process');b=w.create('checklist_builder',['Local'],None,0,None,1,None)
        w.tick();self.finish(w);self.assertEqual(w.get(a['id'])['runs'],[]);self.assertEqual(w.get(b['id'])['runs'][0]['state'],'completed')
        policy.snapshot.return_value={'available_bytes':4*1024**3,'tier':'balanced'};w.tick();self.finish(w);self.assertEqual(w.get(a['id'])['runs'][0]['state'],'completed')
if __name__=='__main__':unittest.main()
