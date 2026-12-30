import os,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app

class ProjectsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.c=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def post(self,path,body):return self.c.post(path,headers=self.h,json=body)
    def get(self,path):return self.c.get(path,headers=self.h)
    def create(self,title):return self.post('/api/projects',{'title':title}).json()['id']
    def test_scope_and_source_provenance_restart(self):
        self.assertEqual(self.c.get('/api/projects').status_code,401)
        a,b=self.create('Project alpha'),self.create('Project beta');pa='/api/projects/'+a;pb='/api/projects/'+b
        self.post(pa+'/memory',{'text':'alpha marker'});self.post(pb+'/memory',{'text':'beta marker'})
        self.post('/api/task',{'text':'remember: global marker'})
        self.assertEqual(self.get(pa+'/memory?q=beta').json()['memory'],[])
        self.assertEqual(self.get(pa+'/memory?q=global').json()['memory'],[])
        sid=self.post('/api/sessions',{'title':'Alpha chat'}).json()['id']
        self.assertTrue(self.post(pa+'/sessions',{'session_id':sid}).json()['linked'])
        self.assertEqual(self.post(pb+'/sessions',{'session_id':sid}).status_code,409)
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':''}):
            msg=self.post('/api/sessions/'+sid+'/messages',{'text':'source marker'}).json()['user']
        source={'source':'session','session_id':sid,'message_id':msg['id']}
        self.assertEqual(self.post(pb+'/memory',source).status_code,400)
        self.assertEqual(self.post(pa+'/memory',{**source,'text':'forged'}).status_code,400)
        memory=self.post(pa+'/memory',source).json();self.assertEqual(memory['text'],'source marker')
        self.assertEqual(self.post(pa+'/memory',source).json()['id'],memory['id'])
        self.assertNotIn(b'source marker',(self.root/'agent.sqlite').read_bytes())
        self.c=TestClient(create_app(self.root));self.assertEqual(self.get(pa+'/memory?q=source').json()['memory'][0]['message_id'],msg['id'])
        self.assertEqual(self.c.delete(pb+'/memory/'+memory['id']+'?confirm=true',headers=self.h).status_code,404)
        self.assertEqual(self.c.delete(pa+'/memory/'+memory['id'],headers=self.h).status_code,409)
        self.assertTrue(self.c.delete(pa+'/memory/'+memory['id']+'?confirm=true',headers=self.h).json()['deleted'])
    def test_revision_approval_snapshot_and_notifications(self):
        a,b=self.create('Project alpha'),self.create('Project beta');pa='/api/projects/'+a;pb='/api/projects/'+b
        self.assertEqual(self.post(pa+'/templates',{'title':'Bad','steps':[{'text':'list memories'}]}).status_code,400)
        draft=self.post(pa+'/templates',{'title':'Review','steps':[{'text':'note: First version'}]}).json();tid=draft['id'];path=pa+'/templates/'+tid
        self.assertEqual(self.post(pb+'/templates/'+tid+'/run',{'expected_revision':1}).status_code,404)
        run=self.post(path+'/run',{'expected_revision':1,'idempotency_key':'first'}).json()
        self.assertEqual(run['status'],'awaiting_approval');self.assertEqual(self.post(path+'/run',{'expected_revision':1,'idempotency_key':'first'}).json()['id'],run['id'])
        self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
        updated=self.post(path+'/revise',{'expected_revision':1,'title':'Updated','steps':[{'text':'note: Second version'}]}).json();self.assertEqual(updated['revision'],2)
        self.assertEqual(self.post(path+'/run',{'expected_revision':1}).status_code,409)
        self.post('/api/tasks/'+run['id']+'/approve',{})
        for _ in range(3):self.app.state.engine.tick()
        self.assertEqual(next((self.root/'notes').glob('*.txt')).read_text(),'First version')
        notice=self.get(pa+'/notifications').json()['notifications'][0];self.assertEqual(notice['status'],'completed');self.assertEqual(notice['revision'],1)
        self.assertEqual(self.get(pb+'/notifications').json()['notifications'],[])
        self.assertFalse(self.post(path+'/disable',{'expected_revision':2}).json()['enabled'])
        self.assertEqual(self.post(path+'/run',{'expected_revision':3}).status_code,409)
    def test_stop_and_invalid_template(self):
        pid=self.create('Project');path='/api/projects/'+pid+'/templates'
        self.assertEqual(self.post(path,{'title':'Unsafe','steps':[{'text':'research: https://example.org/'}]}).status_code,400)
        t=self.post(path,{'title':'Safe','steps':[{'text':'document: Report\nContent'}]}).json()
        self.post('/api/stop',{});self.assertEqual(self.post(path+'/'+t['id']+'/run',{'expected_revision':1}).status_code,409)

if __name__=='__main__':unittest.main()
