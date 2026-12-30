import os,tempfile,time,threading,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.resource_policy import ResourcePolicy,ResourceDeferred,MIB
from local_agent.specialists import Specialists
from local_agent.objectives import ObjectiveStore
from local_agent.sessions import SessionStore

class ResourcePolicyTests(unittest.TestCase):
    def test_admission_pressure_and_release(self):
        value=[3072*MIB];clock=[0.]
        policy=ResourcePolicy(lambda:{'available_bytes':value[0],'source':'fixture'},lambda:clock[0])
        a=policy.try_worker();b=policy.try_worker();self.assertIsNotNone(a);self.assertIsNotNone(b);self.assertIsNone(policy.try_worker())
        value[0]=900*MIB;clock[0]=2.;self.assertEqual(policy.snapshot()['worker_limit'],1);self.assertIsNone(policy.try_worker())
        policy.release(a);self.assertIsNone(policy.try_worker());policy.release(b);model=policy.try_model();self.assertIsNone(policy.try_worker())
        with self.assertRaises(ResourceDeferred):policy.try_model()
        policy.release(model);policy.release(model);self.assertEqual(policy.snapshot()['model_active'],0)
        value[0]=None;clock[0]=4.;self.assertEqual(policy.snapshot()['tier'],'unknown');self.assertFalse(policy.snapshot()['model_allowed'])
    def test_shared_worker_admission_and_real_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            engine=Engine(Path(d));policy=ResourcePolicy(lambda:{'available_bytes':900*MIB,'source':'fixture'})
            specialist=Specialists(engine,policy);self.addCleanup(specialist.close)
            objective=ObjectiveStore(engine,None,policy)
            job=specialist.create('checklist_builder',['Actual local item'],None,0,None,1,None)
            steps=[{'id':'a','role':'testing','args':{'source':'x = 1'},'depends_on':[]}]
            row=objective.create('Waiting local objective',steps);objective.approve(row['id'],row['plan_hash'])
            entered=threading.Event();release=threading.Event();original=specialist._compute
            def instrument(*args):entered.set();release.wait(5);return original(*args)
            with patch.object(specialist,'_compute',side_effect=instrument):
                specialist.tick()
                try:
                    self.assertTrue(entered.wait(3));objective.tick();self.assertEqual(objective.get(row['id'])['steps'][0]['state'],'waiting');self.assertEqual(policy.snapshot()['worker_active'],1)
                finally:release.set()
                for f in specialist.futures:f.result(timeout=5)
            self.assertEqual(specialist.get(job['id'])['runs'][0]['state'],'completed');objective.tick();self.assertEqual(objective.get(row['id'])['status'],'completed');self.assertEqual(policy.snapshot()['worker_active'],0)
    def test_stop_worker_token_released_without_late_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            engine=Engine(Path(d));policy=ResourcePolicy(lambda:{'available_bytes':900*MIB,'source':'fixture'})
            worker=Specialists(engine,policy);self.addCleanup(worker.close);job=worker.create('checklist_builder',['Item'],None,0,None,1,None)
            entered=threading.Event();release=threading.Event();original=worker._compute
            def instrument(*args):entered.set();release.wait(5);return original(*args)
            with patch.object(worker,'_compute',side_effect=instrument):
                worker.tick()
                try:
                    self.assertTrue(entered.wait(3));engine.set_stop(True);worker.stop_running();engine.set_stop(False)
                finally:release.set()
                for future in worker.futures:future.result(timeout=5)
            run=worker.get(job['id'])['runs'][0];self.assertEqual(run['state'],'cancelled');self.assertIsNone(run['result']);self.assertEqual(policy.snapshot()['worker_active'],0)
    def test_unused_parallel_slot_released_before_compute(self):
        with tempfile.TemporaryDirectory() as d:
            engine=Engine(Path(d));policy=ResourcePolicy(lambda:{'available_bytes':4096*MIB,'source':'fixture'});store=ObjectiveStore(engine,None,policy)
            row=store.create('One ready step',[{'id':'a','role':'testing','args':{'source':'a = 1'},'depends_on':[]}]);store.approve(row['id'],row['plan_hash'])
            original=store._compute;observed=[]
            def instrument(*args):
                observed.append(policy.snapshot()['worker_active']);token=policy.try_model();policy.release(token);return original(*args)
            with patch.object(store,'_compute',side_effect=instrument):store.tick()
            self.assertEqual(observed,[1]);self.assertEqual(store.get(row['id'])['status'],'completed');self.assertEqual(policy.snapshot()['worker_active'],0)
    def test_context_trims_history_not_current(self):
        with tempfile.TemporaryDirectory() as d:
            engine=Engine(Path(d));policy=ResourcePolicy(lambda:{'available_bytes':900*MIB,'source':'fixture'});store=SessionStore(engine,policy)
            sid=store.create('Chat')['id'];old='Previous context '+('word '*280);mid,_=store.begin(sid,old);store.finish(sid,mid,None,'model_unavailable')
            mid,prompt=store.begin(sid,'Current exact text');self.assertIn('Current exact text',prompt);self.assertNotIn('Previous context',prompt);store.finish(sid,mid,None,'model_unavailable')
            text='word '*260;mid,prompt=store.begin(sid,text);self.assertIn(text.strip(),prompt)
    def test_critical_model_deferred_truthful_and_deterministic_available(self):
        with tempfile.TemporaryDirectory() as d,patch('local_agent.resource_report.system_memory',return_value={'available_bytes':256*MIB,'total_bytes':4*1024*MIB,'source':'fixture'}),patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.ollama.draft',return_value='Never called') as model:
            app=create_app(Path(d));c=TestClient(app);h={'Authorization':'Bearer '+app.state.engine.token}
            self.assertEqual(c.get('/api/health').json()['model_status'],'resource_deferred')
            self.assertEqual(c.post('/api/chat',headers=h,json={'text':'Hello'}).status_code,503)
            sid=c.post('/api/sessions',headers=h,json={'title':'Chat'}).json()['id'];r=c.post('/api/sessions/'+sid+'/messages',headers=h,json={'text':'Hello'}).json();self.assertEqual(r['model_status'],'resource_deferred');self.assertIsNone(r['assistant'])
            self.assertEqual(c.post('/api/plan',headers=h,json={'text':'note: Local'}).status_code,200);self.assertEqual(c.post('/api/plan',headers=h,json={'text':'Make a plan'}).status_code,503)
            model.assert_not_called()
    def test_model_busy_releases_after_actual_adapter_return(self):
        with tempfile.TemporaryDirectory() as d,patch('local_agent.resource_report.system_memory',return_value={'available_bytes':3072*MIB,'source':'fixture'}),patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}):
            app=create_app(Path(d));c=TestClient(app);h={'Authorization':'Bearer '+app.state.engine.token};entered=threading.Event();release=threading.Event();results=[]
            def model(*args,**kwargs):entered.set();release.wait(5);return 'Synthetic local answer'
            def run():results.append(c.post('/api/chat',headers=h,json={'text':'Hello'}))
            with patch('local_agent.ollama.draft',side_effect=model):
                thread=threading.Thread(target=run);thread.start()
                try:
                    self.assertTrue(entered.wait(3));r=c.post('/api/chat',headers=h,json={'text':'Second'});self.assertEqual(r.status_code,503);self.assertIn('model_busy',r.json()['detail'])
                finally:release.set();thread.join(5)
                self.assertEqual(results[0].status_code,200);self.assertEqual(c.post('/api/chat',headers=h,json={'text':'Third'}).status_code,200)

if __name__=='__main__':unittest.main()
