import tempfile,time,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.document_extract import docx
from local_agent.objectives import natural_commands,parse_commands

class NaturalPlannerTests(unittest.TestCase):
    def test_reproduced_checklist_no_missing_item_and_actual_docx(self):
        prompt='Please prepare a local checklist with exactly three items: inspect requirements, verify results, and write release notes. Then produce a summary report.'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); app=create_app(root)
            with TestClient(app) as c:
                h={'Authorization':'Bearer '+app.state.engine.token}
                r=c.post('/api/objectives/plan',json={'prompt':prompt},headers=h);self.assertEqual(r.status_code,200,r.text)
                plan=r.json(); self.assertEqual(plan['source'],'deterministic');self.assertFalse(plan['executed']);self.assertEqual(plan['steps'][0]['args']['items'],['inspect requirements','verify results','write release notes'])
                r=c.post('/api/objectives',json={'prompt':prompt},headers=h);self.assertEqual(r.status_code,200,r.text); o=r.json();self.assertEqual(o['state'],'awaiting_approval')
                r=c.post('/api/objectives/'+o['id']+'/approve',json={'plan_hash':o['plan_hash']},headers=h);self.assertEqual(r.status_code,200,r.text)
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    state=c.get('/api/objectives/'+o['id'],headers=h).json()
                    if state['state'] in ('completed','failed','cancelled'):break
                    time.sleep(.2)
                self.assertEqual(state['state'],'completed',state);self.assertEqual([x['item'] for x in state['steps'][0]['result']['checklist']],['inspect requirements','verify results','write release notes'])
                r=c.get('/api/artifacts/'+state['steps'][1]['result']['artifact_id']+'/download',headers=h);self.assertEqual(r.status_code,200); self.assertIn('checklist_count=3',docx(r.content)[0]);self.assertIn('Checklist item (not executed): write release notes',docx(r.content)[0])
    def test_natural_note_and_report_preserve_exact_text(self):
        s=natural_commands('Create a local note with the sentence QA diagnostic only, and then make a report.')
        self.assertEqual(s,['note: QA diagnostic only','report: Reviewed objective report'])
        p=parse_commands(s,allow_public=True);self.assertEqual(p[0]['args']['text'],'QA diagnostic only');self.assertEqual(p[1]['depends_on'],['stage_1'])
    def test_report_joins_all_prior_receipts(self):
        p=parse_commands(['note: first','note: second','report: Both'],allow_public=True)
        self.assertEqual(p[-1]['depends_on'],['stage_1','stage_2'])
    def test_deterministic_count_mismatch_and_unsupported_actions_refused(self):
        for p in ['Prepare a checklist with exactly three items: alpha, beta. Then produce a report.','Create a local note with the sentence Hello, and then send an email.']:
            with self.assertRaises(ValueError):natural_commands(p)
        self.assertIsNone(natural_commands('Create a note about legacy text'))
