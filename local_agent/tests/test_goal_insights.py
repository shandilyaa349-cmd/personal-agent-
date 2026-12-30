import tempfile,time,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.goal_insights import GoalInsights
from local_agent.autonomous import AutonomousRuns

class InsightsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.c=TestClient(self.app);self.h={'Authorization':'Bearer '+self.app.state.engine.token}
    def post(self,path,body=None):return self.c.post(path,json=body,headers=self.h)
    def get(self,path):return self.c.get(path,headers=self.h).json()
    def watch(self):return self.post('/api/event-watches',{'title':'Review completion','event_kind':'task_completed','suggestion':'Review the completed local task','throttle_seconds':60}).json()
    def test_watch_approval_dedupe_throttle_pause_restart(self):
        self.assertEqual(self.c.get('/api/event-watches').status_code,401)
        w=self.watch();path='/api/event-watches/'+w['id'];self.assertEqual(w['state'],'awaiting_approval');self.assertEqual(self.watch()['id'],w['id'])
        self.post('/api/task',{'text':'note: Before approval'})
        self.assertEqual(self.post(path+'/approve',{'approval_hash':'a'*64}).status_code,400)
        self.post(path+'/approve',{'approval_hash':w['approval_hash']})
        self.post('/api/task',{'text':'note: After approval'});self.post('/api/task',{'text':'note: Further note'})
        store=GoalInsights(self.app.state.engine);store.tick();store.tick()
        first=self.get('/api/local-suggestions')['suggestions'];self.assertEqual(len(first),1);self.assertEqual(first[0]['text'],'Review the completed local task')
        self.c=TestClient(create_app(self.root));store=GoalInsights(Engine(self.root));store.tick();self.assertEqual(len(self.get('/api/local-suggestions')['suggestions']),1)
        self.assertEqual(self.post(path+'/pause').json()['state'],'paused');self.post('/api/task',{'text':'note: During pause'})
        self.assertEqual(self.post(path+'/resume').json()['state'],'active')
        with store.engine.tx() as c:c.execute('UPDATE event_watches SET last_suggested=0')
        store.tick();self.assertEqual(len(self.get('/api/local-suggestions')['suggestions']),1)
        self.post('/api/task',{'text':'note: New after resume'});store.tick();self.assertEqual(len(self.get('/api/local-suggestions')['suggestions']),2)
        self.assertTrue(self.post('/api/local-suggestions/'+first[0]['id']+'/dismiss').json()['dismissed'])
        self.post('/api/stop');self.post('/api/resume');self.assertEqual(self.get('/api/event-watches')['watches'][0]['state'],'paused')
    def test_real_goal_milestone_metrics(self):
        with TestClient(self.app) as self.c:
            goal=self.post('/api/goals',{'title':'Synthetic goal','steps':[{'text':'note: Goal note'}]}).json();gid=goal['id'];path='/api/goal-insights/'+gid
            self.assertEqual(self.post(path+'/milestones',{'title':'Impossible','target_completed':2}).status_code,400)
            m=self.post(path+'/milestones',{'title':'First run','target_completed':1,'next_action':'Review note'}).json()
            self.assertEqual(m['progress_percent'],0)
            self.post('/api/tasks/'+gid+'/approve')
            for _ in range(100):
                result=self.get(path)
                if result['milestones'][0]['status']=='achieved':break
                time.sleep(.1)
            self.assertEqual(result['completed_runs'],1);self.assertEqual(result['step_states']['completed'],1)
            self.assertEqual(result['milestones'][0]['achieved_run_id'],gid);self.assertEqual(result['milestones'][0]['progress_percent'],100)
            self.assertEqual(len([s for s in self.get('/api/local-suggestions')['suggestions'] if s['source_kind']=='milestone']),1)
    def test_autonomous_pause_resume_stale_claim_and_stop(self):
        store=AutonomousRuns(self.app.state.engine)
        steps=[{'id':'a','tool':'create_note','args':{'text':'First'},'depends_on':[]},{'id':'b','tool':'create_note','args':{'text':'Second'},'depends_on':['a']}]
        run=store.create('Pause',steps);rid=run['id'];base='/api/autonomous/runs/'+rid
        self.post(base+'/approve',{'plan_hash':run['plan_hash']});store.tick();claim=store._claim()
        self.assertEqual(self.post(base+'/pause').json()['status'],'paused');store._perform(*claim);store.tick()
        self.assertEqual(len(list((self.root/'notes').glob('*.txt'))),1)
        self.assertEqual(self.post(base+'/resume').json()['status'],'approved');store.tick();self.assertEqual(self.get(base)['status'],'completed');self.assertEqual(len(list((self.root/'notes').glob('*.txt'))),2)
        run=store.create('Stop paused',steps);store.approve(run['id'],run['plan_hash']);store.pause(run['id']);self.post('/api/stop');self.post('/api/resume');self.assertEqual(store.get(run['id'])['status'],'cancelled')
    def test_unknown_watch_and_scope(self):
        self.assertEqual(self.post('/api/event-watches',{'title':'Bad','event_kind':'external_webhook','suggestion':'Send mail'}).status_code,400)
        self.assertEqual(self.c.get('/api/goal-insights/unknown',headers=self.h).status_code,404)

if __name__=='__main__':unittest.main()
