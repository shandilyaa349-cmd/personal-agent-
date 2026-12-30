import os,tempfile,time,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.backup import _cancel_objectives,_TABLES

class ObjectiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.c=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def post(self,path,body=None):return self.c.post(path,json=body,headers=self.h)
    def get(self,path):return self.c.get(path,headers=self.h).json()
    def stage(self,id,role,args,deps=()):return {'id':id,'role':role,'args':args,'depends_on':list(deps)}
    def wait(self,rid):
        for _ in range(200):
            row=self.get('/api/objectives/'+rid)
            if row['status'] in ('completed','failed','cancelled'):return row
            time.sleep(.1)
        self.fail('Objective did not settle')
    def test_natural_prompt_approval_and_model_preview(self):
        self.assertEqual(self.c.get('/api/objectives').status_code,401)
        roles=self.get('/api/objectives/roles')['roles'];self.assertEqual(len(roles),15);self.assertEqual(sum(r['status']=='local' for r in roles),12)
        with TestClient(self.app) as self.c:
            req={'prompt':'Create a note about Synthetic plan, then make a checklist: Review|Finish','idempotency_key':'one'}
            row=self.post('/api/objectives',req).json();rid=row['id'];self.assertEqual(row['status'],'awaiting_approval');self.assertEqual(row['source'],'deterministic')
            self.assertEqual(self.post('/api/objectives',req).json()['id'],rid)
            self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
            self.assertEqual(self.post('/api/objectives/'+rid+'/approve',{'plan_hash':'a'*64}).status_code,400)
            self.post('/api/objectives/'+rid+'/approve',{'plan_hash':row['plan_hash']});out=self.wait(rid)
            self.assertEqual(out['status'],'completed');self.assertEqual(out['progress'],{'completed':2,'total':2,'failed':0})
            self.assertTrue(all(r['started_at'] and r['finished_at'] for r in out['steps']))
            self.assertEqual(next((self.root/'notes').glob('*.txt')).read_text(),'Synthetic plan')
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.ollama.draft',return_value='["note: Synthetic model preview"]'):
            p=self.post('/api/objectives/plan',{'prompt':'Please prepare a plan'}).json();self.assertEqual(p['source'],'ollama');self.assertFalse(p['executed'])
        self.assertEqual(len(self.get('/api/objectives')['objectives']),1)
    def test_all_local_roles_and_project_scope(self):
        with TestClient(self.app) as self.c:
            a=self.post('/api/projects',{'title':'Alpha'}).json()['id'];b=self.post('/api/projects',{'title':'Beta'}).json()['id']
            self.post('/api/projects/'+a+'/memory',{'text':'Alpha marker mango'});self.post('/api/projects/'+b+'/memory',{'text':'Beta marker mango'})
            artifact=self.post('/api/task',{'text':'document: Alpha\nMango evidence from Alpha'}).json()['id'];selector={'kind':'artifact','artifact_id':artifact};base='/api/projects/'+a+'/documents'
            preview=self.post(base+'/preview',selector).json();self.assertEqual(self.post(base+'/index',{**selector,'expected_digest':preview['source']['digest'],'approval_id':preview['approval_id'],'confirm':True}).status_code,200)
            stages=[self.stage('doc','document',{'kind':'document','title':'Report','body':'Synthetic local report'}),self.stage('mail','communication',{'subject':'Draft','body':'Synthetic email'}),self.stage('research','research',{'query':'mango'}),self.stage('memory','memory',{'query':'mango'}),self.stage('code','software_development',{'source':'def f():\n return 1'}),self.stage('test','testing',{'source':'def f():\n return 1'}),self.stage('security','security',{'source':'import os\nos.system("never run")'}),self.stage('reminder','automation',{'seconds':99,'text':'Local reminder'}),self.stage('verify','verification',{'stage_id':'doc'},['doc']),self.stage('recover','recovery',{'stage_id':'doc'},['doc']),self.stage('resource','resource_optimization',{}),self.stage('report','reporting',{'kind':'report','title':'Evidence report'},['verify','research'])]
            row=self.post('/api/objectives',{'title':'Real local roles','project_id':a,'steps':stages}).json();rid=row['id'];self.post('/api/objectives/'+rid+'/approve',{'plan_hash':row['plan_hash']});out=self.wait(rid)
            self.assertEqual(out['status'],'completed',out);results={s['id']:s['result'] for s in out['steps']}
            self.assertEqual(out['progress']['completed'],12);self.assertIn('Alpha',str(results['research']['matches']));self.assertNotIn('Beta',str(results['memory']['memory']))
            self.assertFalse(results['mail']['sent']);self.assertFalse(results['security']['executed_code']);self.assertTrue(results['test']['passed']);self.assertEqual(results['verify']['sha256'],results['recover']['sha256']);self.assertEqual(results['reminder']['status'],'scheduled')
            self.assertEqual(self.post('/api/projects/'+b+'/documents/preview',{'kind':'artifact','artifact_id':results['doc']['artifact_id']}).status_code,403)
            from local_agent.document_extract import docx
            data=self.c.get('/api/artifacts/'+results['report']['artifact_id']+'/download',headers=self.h).content
            self.assertIn(results['verify']['sha256'],docx(data)[0])
    def test_pause_stop_and_crash_recovery(self):
        from local_agent.objectives import ObjectiveStore
        store=ObjectiveStore(self.app.state.engine,self.app)
        stages=[self.stage('one','document',{'kind':'note','text':'Exactly once'}),self.stage('two','reporting',{'kind':'checklist','items':['Review']},['one'])]
        row=store.create('Recover',stages);rid=row['id'];store.approve(rid,row['plan_hash']);claim=store._claim()
        store._compute(claim[0],claim[1],claim[4],claim[5],claim[3]) # crash after file effect before durable receipt
        with self.app.state.engine.tx() as c:c.execute('UPDATE objective_steps SET lease_until=0')
        restarted=ObjectiveStore(self.app.state.engine,self.app);restarted.tick()
        self.assertEqual(restarted.get(rid)['steps'][0]['attempts'],2);self.assertEqual(len(list((self.root/'notes').glob('*.txt'))),1)
        claim=restarted._claim();restarted.pause(rid);restarted._perform(*claim);self.assertEqual(restarted.get(rid)['status'],'paused')
        restarted.resume(rid);restarted.tick();self.assertEqual(restarted.get(rid)['status'],'completed')
        row=store.create('Stop queued',stages);store.approve(row['id'],row['plan_hash']);store.pause(row['id']);self.post('/api/stop');self.post('/api/resume');self.assertEqual(store.get(row['id'])['status'],'cancelled')
    def test_fail_closed_and_backup_cancel(self):
        self.assertEqual(self.post('/api/objectives',{'steps':[self.stage('bad','browser',{})]}).status_code,400)
        self.assertEqual(self.post('/api/objectives',{'steps':[self.stage('bad','research',{'query':'anything'})]}).status_code,400)
        self.assertEqual(self.post('/api/objectives',{'steps':[self.stage('bad','document',{'kind':'note','text':'x','path':'outside'})]}).status_code,400)
        with TestClient(self.app) as self.c:
            row=self.post('/api/objectives',{'steps':[self.stage('bad','testing',{'source':'def invalid('}),self.stage('next','document',{'kind':'note','text':'Do not write'},['bad'])]}).json();rid=row['id'];self.post('/api/objectives/'+rid+'/approve',{'plan_hash':row['plan_hash']});out=self.wait(rid)
            self.assertEqual(out['status'],'failed');self.assertFalse(out['steps'][0]['result']['passed']);self.assertEqual(out['steps'][1]['state'],'cancelled')
        row=self.post('/api/objectives',{'prompt':'note: Pending'}).json();self.assertIn('objective_steps',_TABLES)
        db=sqlite3.connect(':memory:');source=sqlite3.connect(self.root/'agent.sqlite');source.backup(db);source.close()
        _cancel_objectives(db,{'objective_runs','objective_steps'});self.assertEqual(db.execute('SELECT state FROM objective_runs WHERE id=?',(row['id'],)).fetchone()[0],'cancelled');db.close()

if __name__=='__main__':unittest.main()
