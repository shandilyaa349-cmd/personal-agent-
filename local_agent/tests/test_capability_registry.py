import unittest
from fastapi import HTTPException
from local_agent.capability_registry import registry, skills, skill_preview, SkillInput
from local_agent.engine import plan

class RegistryTests(unittest.TestCase):
 def test_registry_truthful(self):
  result=registry()['connectors']; self.assertEqual(len({r['id'] for r in result}),len(result))
  for n in ('mcp','tinyfish','whatsapp'):
   row=next(r for r in result if r['id']==n)
   self.assertEqual(row['status'],'not_implemented');self.assertEqual(row['operations'],[])
  for n in ('gmail','calendar','drive'):
   row=next(r for r in result if r['id']==n)
   self.assertEqual(row['status'],'adapter_present_account_unverified');self.assertTrue(row['operations']);self.assertNotIn('send',row['operations'])
  github=next(r for r in result if r['id']=='github')
  self.assertEqual(github['status'],'adapter_present_account_unverified')
  self.assertNotIn('send',github['operations'])
 def test_skills_all_valid_and_not_executed(self):
  for item in skills()['skills']:
   r=skill_preview(item['id'],SkillInput(title='Meeting prep',body='Write questions and review notes.'))
   self.assertFalse(r['executed']);self.assertTrue(r['approval_required'])
   self.assertEqual(len(r['steps']),2)
   for s in r['steps']: self.assertEqual(s['kind'],plan(s['text'])[0])
 def test_unsafe_input_rejected(self):
  for title,body in [('a\nb','safe'),('qa','note, then open app: calculator'),('qa','password private')]:
   with self.assertRaises(HTTPException):skill_preview('review_reminder',SkillInput(title=title,body=body))
 def test_unknown_skill(self):
  with self.assertRaises(HTTPException):skill_preview('arbitrary-code',SkillInput(title='Test',body='Test'))
 def test_title_cannot_control_output_path(self):
  r=skill_preview('workspace_checklist',SkillInput(title='../../Escape',body='Safe'))
  self.assertEqual(r['steps'][1]['text'],'workspace read: skills/escape.md')
