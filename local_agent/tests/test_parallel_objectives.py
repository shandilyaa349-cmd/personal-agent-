import threading,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore

class ParallelObjectiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.store=ObjectiveStore(self.app.state.engine,self.app)
        self.c=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def post(self,path,obj=None):return self.c.post(path,json=obj,headers=self.h)
    def suggestions(self):return self.c.get('/api/local-suggestions',headers=self.h).json()['suggestions']
    def step(self,id,role,args,deps=()):return {'id':id,'role':role,'args':args,'depends_on':list(deps)}
    def test_two_real_independent_static_roles_and_dependency(self):
        steps=[self.step('a','software_development',{'source':'def sample():\n return 1'}),self.step('b','testing',{'source':'value = 1'}),self.step('c','document',{'kind':'note','text':'After both'},['a','b'])]
        row=self.store.create('Parallel local',steps,notify_terminal=True);rid=row['id'];self.store.approve(rid,row['plan_hash'])
        original=self.store._compute;barrier=threading.Barrier(2);threads=set();lock=threading.Lock()
        def instrument(*args):
            with lock:threads.add(threading.get_ident())
            barrier.wait(5)
            return original(*args)
        with patch.object(self.store,'_compute',side_effect=instrument):self.store.tick()
        self.assertEqual(len(threads),2)
        intermediate=self.store.get(rid);self.assertEqual([s['state'] for s in intermediate['steps']],['completed','completed','waiting'])
        self.assertEqual(intermediate['steps'][0]['result']['functions'],['sample']);self.assertTrue(intermediate['steps'][1]['result']['passed'])
        self.assertLess(intermediate['steps'][0]['started_at'],intermediate['steps'][1]['finished_at']);self.assertLess(intermediate['steps'][1]['started_at'],intermediate['steps'][0]['finished_at'])
        self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
        self.store.tick();self.assertEqual(self.store.get(rid)['status'],'completed');self.assertEqual(next((self.root/'notes').glob('*.txt')).read_text(),'After both')
        hits=[s for s in self.suggestions() if s['source_id']==rid];self.assertEqual(len(hits),1);self.assertEqual(hits[0]['source_kind'],'objective')
        self.c=TestClient(create_app(self.root));self.assertEqual(len([s for s in self.suggestions() if s['source_id']==rid]),1)
    def test_parallel_failed_sibling_receipt_discarded(self):
        row=self.store.create('Failure',[self.step('a','testing',{'source':'def broken('}),self.step('b','security',{'source':'import os'}),self.step('c','document',{'kind':'note','text':'Never'},['a','b'])],notify_terminal=True);rid=row['id'];self.store.approve(rid,row['plan_hash'])
        original=self.store._compute;entered=threading.Event();release=threading.Event()
        def instrument(r,s,role,args,receipt):
            if s=='b':entered.set();release.wait(5)
            elif s=='a':entered.wait(5)
            return original(r,s,role,args,receipt)
        with patch.object(self.store,'_compute',side_effect=instrument):
            t=threading.Thread(target=self.store.tick);t.start()
            try:
                self.assertTrue(entered.wait(3))
                for _ in range(50):
                    if self.store.get(rid)['status']=='failed':break
                    time.sleep(.02)
                self.assertEqual(self.store.get(rid)['status'],'failed')
            finally:release.set();t.join(6)
        row=self.store.get(rid);self.assertEqual([s['state'] for s in row['steps']],['failed','cancelled','cancelled']);self.assertIsNone(row['steps'][1]['result']);self.assertEqual(list((self.root/'notes').glob('*.txt')),[])
        self.assertEqual([s['event_id'] for s in self.suggestions() if s['source_id']==rid],['terminal:failed'])
    def test_stop_resume_latched_during_parallel_work(self):
        row=self.store.create('Stop local',[self.step('a','testing',{'source':'a = 1'}),self.step('b','testing',{'source':'b = 2'})]);rid=row['id'];self.store.approve(rid,row['plan_hash'])
        original=self.store._compute;entered=threading.Barrier(3);release=threading.Event()
        def instrument(*args):entered.wait(5);release.wait(5);return original(*args)
        with patch.object(self.store,'_compute',side_effect=instrument):
            t=threading.Thread(target=self.store.tick);t.start()
            try:
                entered.wait(5);self.post('/api/stop');self.post('/api/resume')
            finally:release.set();t.join(6)
        row=self.store.get(rid);self.assertEqual(row['status'],'cancelled');self.assertTrue(all(s['result'] is None for s in row['steps']));self.assertEqual(self.suggestions(),[])
    def test_opt_in_idempotency_and_legacy_migration(self):
        steps=[self.step('a','testing',{'source':'a = 1'})];row=self.store.create('Legacy',steps,idem='legacy')
        with self.app.state.engine.tx() as c:c.execute('ALTER TABLE objective_runs DROP COLUMN notify_terminal')
        migrated=ObjectiveStore(self.app.state.engine,self.app)
        self.assertFalse(migrated.get(row['id'])['notify_terminal']);self.assertEqual(migrated.create('Legacy',steps,idem='legacy')['id'],row['id'])
        with self.assertRaises(ValueError):migrated.create('Legacy',steps,idem='legacy',notify_terminal=True)
        migrated.approve(row['id'],row['plan_hash']);migrated.tick();self.assertEqual(migrated.get(row['id'])['status'],'completed');self.assertEqual(self.suggestions(),[])

if __name__=='__main__':unittest.main()
