import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.autonomous import AutonomousRuns

class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.c=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def post(self,path,body):return self.c.post(path,json=body,headers=self.h)
    def step(self,id,tool,args,deps=()):return {'id':id,'tool':tool,'args':args,'depends_on':list(deps)}
    def create_run(self,steps,idem=None):return self.post('/api/autonomous/runs',{'title':'Test local plan','steps':steps,'idempotency_key':idem})
    def get(self,rid):return self.c.get('/api/autonomous/runs/'+rid,headers=self.h).json()
    def wait(self,rid):
        for _ in range(100):
            row=self.get(rid)
            if row['status'] in ('completed','failed','cancelled'):return row
            time.sleep(.1)
        self.fail('Execution did not settle')
    def test_approved_dag_receipts_and_idempotency(self):
        self.assertEqual(self.c.get('/api/autonomous/runs').status_code,401)
        with TestClient(self.app) as self.c:
            artifact=self.post('/api/task',{'text':'document: Test\nSynthetic content'}).json()['id']
            steps=[self.step('second','create_note',{'text':'Verified note'},['first']),self.step('first','artifact_verifier',{'artifact_id':artifact}),self.step('third','checklist_builder',{'items':['Review note']},['second'])]
            row=self.create_run(steps,'once').json();rid=row['id'];self.assertEqual(row['status'],'awaiting_approval')
            self.assertEqual(self.create_run(steps,'once').json()['id'],rid)
            self.assertEqual(self.post('/api/autonomous/runs/'+rid+'/approve',{'plan_hash':'a'*64}).status_code,400)
            self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
            self.post('/api/autonomous/runs/'+rid+'/approve',{'plan_hash':row['plan_hash']})
            result=self.wait(rid);self.assertEqual(result['status'],'completed')
            self.assertEqual([s['state'] for s in result['steps']],['completed']*3)
            self.assertEqual(result['steps'][1]['result']['artifact_id'],artifact)
            self.assertEqual(next((self.root/'notes').glob('*.txt')).read_text(),'Verified note')
            self.assertFalse(result['steps'][2]['result']['checklist'][0]['done'])
    def test_model_preview_and_invalid_dag(self):
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.ollama.draft',return_value='["note: Draft","checklist: Review|Finish"]'):
            r=self.post('/api/autonomous/plan',{'text':'Prepare my plan'}).json();self.assertEqual(r['source'],'ollama');self.assertFalse(r['executed']);self.assertEqual(r['steps'][1]['depends_on'],['step_1'])
        self.assertEqual(self.c.get('/api/autonomous/runs',headers=self.h).json()['runs'],[])
        self.assertEqual(self.create_run([self.step('a','create_note',{'text':'A'},['b']),self.step('b','create_note',{'text':'B'},['a'])]).status_code,400)
        self.assertEqual(self.create_run([self.step('a','shell',{'command':'no'})]).status_code,400)
        self.assertEqual(self.create_run([self.step('a','create_note',{'text':'A','path':'outside'})]).status_code,400)
    def test_retry_failure_cancels_dependent(self):
        with TestClient(self.app) as self.c:
            row=self.create_run([self.step('first','artifact_verifier',{'artifact_id':'a'*32}),self.step('next','create_note',{'text':'Never write'},['first'])]).json()
            self.post('/api/autonomous/runs/'+row['id']+'/approve',{'plan_hash':row['plan_hash']})
            result=self.wait(row['id']);self.assertEqual(result['status'],'failed');self.assertEqual(result['steps'][0]['attempts'],2);self.assertEqual(result['steps'][1]['state'],'cancelled');self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
    def test_restart_recovery_exact_note_and_stop(self):
        e=Engine(self.root);a=AutonomousRuns(e)
        row=a.create('Crash recovery',[self.step('first','create_note',{'text':'Exactly once'})]);a.approve(row['id'],row['plan_hash']);claim=a._claim()
        a._compute(claim[4],claim[5],claim[3]) # simulate crash before durable completion
        with e.tx() as c:c.execute('UPDATE autonomous_steps SET lease_until=0')
        restarted=AutonomousRuns(Engine(self.root));restarted.tick();result=restarted.get(row['id'])
        self.assertEqual(result['status'],'completed');self.assertEqual(result['steps'][0]['attempts'],2);self.assertEqual(len(list((self.root/'notes').glob('*.txt'))),1)
        queued=self.create_run([self.step('x','create_note',{'text':'Never write'})]).json();self.post('/api/stop',{});self.post('/api/resume',{})
        self.assertEqual(self.get(queued['id'])['status'],'cancelled');self.assertEqual(self.post('/api/autonomous/runs/'+queued['id']+'/approve',{'plan_hash':queued['plan_hash']}).status_code,409)

if __name__=='__main__':unittest.main()
