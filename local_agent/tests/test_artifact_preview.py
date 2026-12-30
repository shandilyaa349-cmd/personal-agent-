from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from local_agent.app import create_app

class ArtifactPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve(); self.app=create_app(self.root)
        self.client=TestClient(self.app); self.auth={'Authorization':'Bearer '+self.app.state.engine.token}
    def artifact(self,text):
        r=self.client.post('/api/task',headers=self.auth,json={'text':text}); self.assertEqual(r.status_code,200,r.text)
        task=r.json()
        base='/api/artifacts/'+task['id']
        if task['kind']=='document':
            self.assertEqual(task['status'],'completed')  # existing direct local document command
        else:
            self.assertEqual(task['status'],'awaiting_approval')
            self.assertEqual(self.client.get(base+'/preview',headers=self.auth).status_code,404)
            r=self.client.post('/api/tasks/'+task['id']+'/approve',headers=self.auth); self.assertEqual(r.json()['status'],'completed',r.text)
        self.assertEqual(self.client.get(base+'/preview').status_code,401)
        return base,task['id']
    def test_docx_text_exact_without_execution_and_tamper(self):
        base,uid=self.artifact('Document: Local test\nA <script>literal</script> & B\nRow\tvalue')
        r=self.client.get(base+'/preview',headers=self.auth); self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['text'],'Local test\nA <script>literal</script> & B\nRow\tvalue')
        self.assertTrue(r.json()['untrusted_content']); self.assertEqual(r.headers['cache-control'],'no-store')
        self.assertEqual(self.client.get(base+'/download',headers=self.auth).status_code,200)
        (self.root/'artifacts'/(uid+'.docx')).write_bytes(b'tampered')
        self.assertEqual(self.client.get(base+'/preview',headers=self.auth).status_code,409)
    def test_pdf_exact_literal_escapes_and_other_format_honest(self):
        base,_=self.artifact('pdf: Local report\nPrice (USD) \\ 10, caf\u00e9')
        r=self.client.get(base+'/preview',headers=self.auth); self.assertEqual(r.status_code,200,r.text)
        self.assertIn('Price (USD) \\ 10, caf\u00e9',r.json()['text']); self.assertEqual(r.json()['format'],'pdf_text')
        self.assertTrue(self.client.get(base+'/download',headers=self.auth).content.startswith(b'%PDF-'))
        base,_=self.artifact('xlsx: Data\nName,Count\nA,2')
        r=self.client.get(base+'/preview',headers=self.auth); self.assertEqual(r.json()['format'],'download_only'); self.assertIsNone(r.json()['text'])
