import os,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore,parse_commands
from local_agent.backup import _cancel_objectives


class ConditionalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root)
        self.store=ObjectiveStore(self.app.state.engine,self.app)
        self.client=TestClient(self.app);self.client.headers['Authorization']='Bearer '+self.app.state.engine.token
    @staticmethod
    def stage(id,role,args,deps=(),**extra):return {'id':id,'role':role,'args':args,'depends_on':list(deps),**extra}
    def plan(self,source):
        return parse_commands(['independent security scan: '+source,'if stage_1 findings present: note: Review flagged constructs','if stage_1 findings absent: note: No flagged constructs','report: Static review evidence'],allow_public=True)
    def run_plan(self,source):
        steps=self.plan(source)
        self.assertEqual(steps[3]['depends_on'],['stage_1','stage_2','stage_3'])
        row=self.store.create('Conditional static review',steps)
        self.assertEqual(len(list((self.root/'notes').glob('*.txt'))),0)
        self.store.approve(row['id'],row['plan_hash'])
        for _ in range(8):
            self.store.tick()
            out=self.store.get(row['id'])
            if out['state'] in ('completed','failed','cancelled'):break
        return out
    def test_true_branch_actual_child_report_and_restart(self):
        out=self.run_plan('import os')
        self.assertEqual(out['state'],'completed',out)
        self.assertEqual([s['state'] for s in out['steps']],['completed','completed','skipped','completed'])
        receipt=out['steps'][0]['result']['worker_receipt']
        self.assertTrue(receipt['independent_process']);self.assertNotEqual(receipt['pid'],os.getpid());self.assertEqual(receipt['exit_code'],0)
        self.assertTrue(out['steps'][1]['result']['condition_receipt']['predicate_matched'])
        self.assertEqual(out['steps'][2]['attempts'],0);self.assertEqual(out['steps'][2]['result']['observed_findings_count'],1)
        self.assertEqual([p.read_text() for p in (self.root/'notes').glob('*.txt')],['Review flagged constructs'])
        from local_agent.document_extract import docx
        data=self.app.state.engine.artifact_download(out['steps'][3]['result']['artifact_id'])[0]
        report=docx(data)[0];self.assertIn('Stage stage_3: skipped',report);self.assertIn('Stage stage_2: completed',report)
        reopened=ObjectiveStore(self.app.state.engine,self.app);reopened.tick()
        self.assertEqual(reopened.get(out['id']),out)
        self.assertEqual(out['progress'],{'completed':3,'total':4,'failed':0,'skipped':1})
    def test_false_branch_actual_child(self):
        out=self.run_plan('value = 1')
        self.assertEqual(out['state'],'completed',out)
        self.assertEqual([s['state'] for s in out['steps']],['completed','skipped','completed','completed'])
        self.assertEqual([p.read_text() for p in (self.root/'notes').glob('*.txt')],['No flagged constructs'])
    def test_failed_child_syntax_no_effect(self):
        out=self.run_plan('def broken(')
        self.assertEqual(out['state'],'failed',out)
        self.assertFalse(out['steps'][0]['result']['passed']);self.assertNotEqual(out['steps'][0]['result']['worker_receipt']['pid'],os.getpid())
        self.assertTrue(all(s['state']=='cancelled' for s in out['steps'][1:]))
        self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
    def test_stop_kills_actual_claimed_child_and_discards_receipt(self):
        row=self.store.create('Cancellation',self.plan('import os'));self.store.approve(row['id'],row['plan_hash'])
        original=self.store.isolated_worker._start;entered=threading.Event();release=threading.Event();children=[]
        def start(*args):
            proc=original(*args);children.append(proc);entered.set();release.wait(8);return proc
        with patch.object(self.store.isolated_worker,'_start',side_effect=start):
            thread=threading.Thread(target=self.store.tick);thread.start()
            try:
                self.assertTrue(entered.wait(5));self.store.cancel(row['id'])
                self.assertIsNotNone(children[0].poll())
            finally:release.set();thread.join(10)
        self.assertFalse(thread.is_alive())
        out=self.store.get(row['id']);self.assertEqual(out['state'],'cancelled')
        self.assertTrue(all(s['result'] is None for s in out['steps']))
        self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
    def test_parallel_plan_actual_separate_receipts_and_report(self):
        steps=parse_commands(['parallel: independent inspect code: def f():\n return 1','parallel: independent check syntax: value = 2','report: Static checks'],allow_public=True)
        row=self.store.create('Two scoped independent specialists',steps);self.store.approve(row['id'],row['plan_hash'])
        self.store.tick();out=self.store.get(row['id'])
        self.assertEqual([s['state'] for s in out['steps']],['completed','completed','waiting'])
        a,b=(s['result'] for s in out['steps'][:2]);self.assertEqual(a['functions'],['f']);self.assertTrue(b['passed'])
        self.assertNotEqual(a['worker_receipt']['pid'],b['worker_receipt']['pid'])
        self.store.tick();self.assertEqual(self.store.get(row['id'])['state'],'completed')
    def test_typed_gate_validation_exact_approval_and_resource_deferral(self):
        req={'title':'Typed gate','steps':self.plan('import os'),'idempotency_key':'gate'}
        self.assertEqual(self.client.post('/api/objectives',json={**req,'steps':[self.stage('a','document',{'kind':'note','text':'x'},when={'stage_id':'no','predicate':'findings_present'})]}).status_code,400)
        row=self.client.post('/api/objectives',json=req).json();self.assertEqual(row['steps'][1]['when']['predicate'],'findings_present')
        changed=self.plan('import os');changed[1]['when']['predicate']='findings_absent'
        self.assertEqual(self.client.post('/api/objectives',json={**req,'steps':changed}).status_code,400)
        self.assertEqual(self.client.post('/api/objectives/'+row['id']+'/approve',json={'plan_hash':'a'*64}).status_code,400)
        self.assertEqual(self.client.post('/api/objectives/'+row['id']+'/approve',json={'plan_hash':row['plan_hash']}).status_code,200)
        policy=Mock();policy.try_worker.return_value='a';policy.snapshot.return_value={'isolated_worker_allowed':False}
        denied=ObjectiveStore(self.app.state.engine,self.app,policy);denied.tick()
        out=denied.get(row['id']);self.assertEqual(out['steps'][0]['attempts'],0);self.assertEqual(out['steps'][0]['state'],'waiting')
    def test_actual_http_scheduler_natural_prompt_review_and_branch_receipts(self):
        # Admission sample only; the HTTP endpoints, durable scheduler, child
        # process and generated artifact bytes are real. CI host RAM varies.
        prompt='workflow: independent security scan: import os; if stage_1 findings present: note: Review flagged constructs; if stage_1 findings absent: note: No flagged constructs; report: Static review evidence'
        with patch('local_agent.resource_report.system_memory',return_value={'available_bytes':3*1024**3,'source':'synthetic admission sample'}):
            app=create_app(self.root)
            with TestClient(app) as client:
                client.headers['Authorization']='Bearer '+app.state.engine.token
                proposal=client.post('/api/objectives/plan',json={'prompt':prompt})
                self.assertEqual(proposal.status_code,200,proposal.text)
                self.assertFalse(proposal.json()['executed'])
                self.assertEqual(proposal.json()['steps'][2]['when']['predicate'],'findings_absent')
                draft=client.post('/api/objectives',json={'prompt':prompt}).json()
                self.assertEqual(draft['state'],'awaiting_approval')
                self.assertEqual(client.post('/api/objectives/'+draft['id']+'/approve',json={'plan_hash':draft['plan_hash']}).status_code,200)
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    out=client.get('/api/objectives/'+draft['id']).json()
                    if out['state'] in ('failed','completed','cancelled'):break
                    time.sleep(.1)
                self.assertEqual(out['state'],'completed',out)
                self.assertTrue(out['steps'][0]['result']['worker_receipt']['independent_process'])
                self.assertEqual(out['steps'][2]['state'],'skipped')
                artifact=out['steps'][3]['result']['artifact_id']
                download=client.get('/api/artifacts/'+artifact+'/download')
                self.assertEqual(download.status_code,200)
                from local_agent.document_extract import docx
                self.assertIn('Stage stage_3: skipped',docx(download.content)[0])
    def test_claim_restart_and_cancel_preserves_skips(self):
        count=self.plan('import os');row=self.store.create('Restart',count);self.store.approve(row['id'],row['plan_hash']);claim=self.store._claim()
        self.assertEqual(claim[1],'stage_1')
        with self.app.state.engine.tx() as c:c.execute("UPDATE objective_steps SET lease_until=0 WHERE run_id=?",(row['id'],))
        fresh=ObjectiveStore(self.app.state.engine,self.app);fresh.tick()
        self.assertEqual(fresh.get(row['id'])['steps'][0]['attempts'],2)
        fresh.tick();claim=fresh._claim();self.assertEqual(claim[1],'stage_4')
        self.assertEqual(fresh.get(row['id'])['steps'][2]['state'],'skipped')
        cancelled=fresh.cancel(row['id']);self.assertEqual(cancelled['steps'][2]['state'],'skipped')
        with self.app.state.engine.tx() as c:_cancel_objectives(c,{'objective_runs','objective_steps'})
        self.assertEqual(fresh.get(row['id'])['steps'][2]['state'],'skipped')

if __name__=='__main__':unittest.main()
