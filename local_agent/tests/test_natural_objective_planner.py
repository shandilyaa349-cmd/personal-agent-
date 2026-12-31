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

    def test_quoted_note_is_data_and_counted_checklist_preserves_phrases(self):
        text='Review, and then send an email. Then wait.'
        prompt=f'Create a local note with the sentence "{text}". Then prepare a checklist with exactly three items: verify user and role, inspect logs, and write report. Then produce a report.'
        items=['verify user and role','inspect logs','write report']
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            app=create_app(root)
            with TestClient(app) as c:
                h={'Authorization':'Bearer '+app.state.engine.token}
                preview=c.post('/api/objectives/plan',json={'prompt':prompt},headers=h)
                self.assertEqual(preview.status_code,200,preview.text)
                plan=preview.json()
                self.assertEqual([v['role'] for v in plan['steps']],['document','reporting','reporting'])
                self.assertEqual(plan['steps'][0]['args']['text'],text)
                self.assertEqual(plan['steps'][1]['args']['items'],items)
                self.assertFalse(plan['executed'])
                r=c.post('/api/objectives',json={'prompt':prompt},headers=h)
                self.assertEqual(r.status_code,200,r.text)
                row=r.json()
                self.assertEqual(row['state'],'awaiting_approval')
                self.assertEqual(list((root/'notes').glob('*.txt')),[])
                r=c.post('/api/objectives/'+row['id']+'/approve',json={'plan_hash':row['plan_hash']},headers=h)
                self.assertEqual(r.status_code,200,r.text)
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    state=c.get('/api/objectives/'+row['id'],headers=h).json()
                    if state['state'] in ('completed','failed','cancelled'):break
                    time.sleep(.2)
                self.assertEqual(state['state'],'completed',state)
                self.assertEqual(next((root/'notes').glob('*.txt')).read_text(encoding='utf-8'),text)
                self.assertEqual([x['item'] for x in state['steps'][1]['result']['checklist']],items)
                artifact=state['steps'][2]['result']['artifact_id']
                result=c.get('/api/artifacts/'+artifact+'/download',headers=h)
                self.assertEqual(result.status_code,200)
                self.assertIn('Checklist item (not executed): verify user and role',docx(result.content)[0])

    def test_quoted_note_does_not_hide_unsupported_suffix(self):
        for prompt in (
            'Create a local note with the sentence "Safe", and then send an email.',
            'Create a local note with the sentence "Safe, and then send an email.',
            'Create a local note with the sentence "Safe" followed by a second action.',
            'Create a local note with the sentence "Safe", and then',
        ):
            with self.subTest(prompt=prompt),self.assertRaises(ValueError):
                natural_commands(prompt)
        self.assertEqual(natural_commands("Create a local note with the sentence 'Don't panic, and then wait.'"),["note: Don't panic, and then wait."])

    def test_explicit_checklist_count_disambiguates_conjunctions(self):
        tests=[
            ('exactly one item: verify identity and role',['verify identity and role']),
            ('three items: verify identity and role, inspect logs and report findings',['verify identity and role','inspect logs','report findings']),
            ('items: alpha, beta and gamma',['alpha','beta','gamma']),
        ]
        for clause,expected in tests:
            with self.subTest(clause=clause):
                self.assertEqual(parse_commands(natural_commands('Create a local checklist with '+clause),allow_public=True)[0]['args']['items'],expected)
        with self.assertRaises(ValueError):
            natural_commands('Create a local checklist with exactly one item: one, two')

    def test_exact_public_source_report_natural_preview_scope_and_approval(self):
        from unittest.mock import patch
        prompt='Read the public page https://www.iana.org/help/example-domains, extract why these domains are reserved, then prepare a cited Word report for me.'
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp).resolve())
            with TestClient(app) as c,patch('local_agent.research._research_single') as fetch:
                h={'Authorization':'Bearer '+app.state.engine.token}
                denied=c.post('/api/objectives/plan',json={'prompt':prompt},headers=h)
                self.assertEqual(denied.status_code,400,denied.text)
                self.assertIn('Select a project',denied.text)
                pid=c.post('/api/projects',json={'title':'Scoped research'},headers=h).json()['id']
                req={'prompt':prompt,'project_id':pid}
                preview=c.post('/api/objectives/plan',json=req,headers=h)
                self.assertEqual(preview.status_code,200,preview.text)
                plan=preview.json()
                self.assertFalse(plan['executed'])
                self.assertEqual(plan['source'],'deterministic')
                self.assertEqual(plan['steps'][0]['args'],{'url':'https://www.iana.org/help/example-domains','query':'why these domains are reserved'})
                self.assertEqual(plan['steps'][1]['depends_on'],['stage_1'])
                row=c.post('/api/objectives',json=req,headers=h).json()
                self.assertEqual(row['state'],'awaiting_approval')
                self.assertEqual(c.post('/api/objectives/'+row['id']+'/approve',json={'plan_hash':'0'*64},headers=h).status_code,400)
                fetch.assert_not_called()
                for bad in (
                    prompt.replace('www.iana.org','localhost'),
                    prompt.replace('https://','http://'),
                    prompt.replace('example-domains','example-domains?token=x'),
                    prompt.replace('then prepare','then send'),
                    prompt.replace('domains are reserved','domains are reserved and upload records'),
                    prompt+' Then send an email.',
                ):
                    with self.subTest(bad=bad):
                        self.assertEqual(c.post('/api/objectives/plan',json={'prompt':bad,'project_id':pid},headers=h).status_code,400)
                fetch.assert_not_called()
