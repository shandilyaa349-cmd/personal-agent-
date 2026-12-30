import tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.specialists import Specialists

class SpecialistTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.app=create_app(self.root)
        self.client=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def create(self,**kw):return self.client.post('/api/specialists/jobs',headers=self.h,json=kw)
    def wait(self,jid):
        for _ in range(100):
            result=self.client.get('/api/specialists/jobs/'+jid,headers=self.h).json()
            if result['runs'] and result['runs'][0]['state']!='running':return result
            time.sleep(.05)
        self.fail('Worker did not finish')
    def test_actual_roles_auth_idempotency(self):
        self.assertEqual(self.client.get('/api/specialists/jobs').status_code,401)
        with TestClient(self.app) as self.client:
            artifact=self.client.post('/api/task',headers=self.h,json={'text':'document: Test\nSynthetic content'}).json()['id']
            a=self.create(role='artifact_verifier',artifact_id=artifact).json()
            b=self.create(role='checklist_builder',items=['One item','Another item'],idempotency_key='test').json()
            self.assertEqual(self.create(role='checklist_builder',items=['One item','Another item'],idempotency_key='test').json()['id'],b['id'])
            self.assertEqual(self.create(role='checklist_builder',items=['Different'],idempotency_key='test').status_code,400)
            result=self.wait(a['id'])['runs'][0];self.assertEqual(result['state'],'completed');self.assertEqual(len(result['result']['sha256']),64)
            result=self.wait(b['id'])['runs'][0];self.assertEqual(result['result']['checklist'][1]['item'],'Another item')
    def test_two_roles_concurrent_and_stop_latched(self):
        e=Engine(self.root);workers=Specialists(e);self.addCleanup(workers.close)
        a=workers.create('checklist_builder',['One'],None,0,None,1,None)
        b=workers.create('artifact_verifier',None,'a'*32,0,None,1,None)
        both=threading.Barrier(3);release=threading.Event()
        def compute(role,payload):both.wait(3);release.wait(3);return {'result':'late'}
        with patch.object(workers,'_compute',side_effect=compute):
            workers.tick()
            try:
                both.wait(3);e.set_stop(True);workers.stop_running();e.set_stop(False)
            finally:release.set()
            for f in workers.futures:f.result(timeout=3)
        for row in (a,b):
            result=workers.get(row['id']);self.assertEqual(result['runs'][0]['state'],'cancelled');self.assertIsNone(result['runs'][0]['result'])
    def test_expired_lease_recovery_no_duplicate(self):
        e=Engine(self.root);w=Specialists(e);self.addCleanup(w.close)
        job=w.create('checklist_builder',['Recovered'],None,0,None,1,None);claim=w._claim()
        with e.tx() as c:c.execute('UPDATE specialist_runs SET lease_until=0')
        restarted=Specialists(Engine(self.root));self.addCleanup(restarted.close);restarted.tick()
        for f in restarted.futures:f.result(timeout=3)
        w._perform(*claim) # old worker stale lease must not overwrite completion
        result=restarted.get(job['id']);self.assertEqual(len(result['runs']),1);self.assertEqual(result['runs'][0]['state'],'completed')
    def test_future_cancel(self):
        with TestClient(self.app) as self.client:
            job=self.create(role='checklist_builder',items=['Never run'],delay_seconds=1).json()
            self.client.post('/api/specialists/jobs/'+job['id']+'/cancel',headers=self.h)
            time.sleep(1.7)
            self.assertEqual(self.client.get('/api/specialists/jobs/'+job['id'],headers=self.h).json()['runs'],[])
            self.assertEqual(self.create(role='unknown',items=['Invalid']).status_code,400)

if __name__=='__main__':unittest.main()
