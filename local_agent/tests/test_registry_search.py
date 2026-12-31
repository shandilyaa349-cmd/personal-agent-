import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
class RegistryTests(unittest.TestCase):
 def test_exact_approval_and_inert_results(self):
    with tempfile.TemporaryDirectory() as tmp:
        app=create_app(Path(tmp).resolve());c=TestClient(app);h={"Authorization":"Bearer "+app.state.engine.token}
        pid=c.post('/api/projects',headers=h,json={'title':'Registry fixture'}).json()['id']
        base='/api/projects/'+pid+'/source-discoveries/registry'
        self.assertEqual(c.post(base+'/preview',headers=h,json={'query':'foo@example.com'}).status_code,400)
        result=c.post(base+'/preview',headers=h,json={'query':'finance'}).json()
        self.assertFalse(result['network_used'])
        source={'url':result['scope']['url'],'status':'fetched','raw_body_sha256':'a'*64,'excerpt':'fixture','title':'registry fixture','fetched_at_utc':'2026-12-30T00:00:00Z','links':[{'href':'/company/12345678','label':'Known fixture'}, {'href':'https://evil.example/company/12345678','label':'evil'}, {'href':'/company/ABCDEF12?track=1','label':'bad'}]}
        with patch('local_agent.project_source_discovery._registry_fetch',return_value=source) as fetch:
            req={'query':'finance','approval_id':result['approval_id'],'confirm':True}
            self.assertNotEqual(c.post(base+'/run',headers=h,json={**req,'query':'different'}).status_code,200)
            fetch.assert_not_called()
            req['approval_id']=c.post(base+'/preview',headers=h,json={'query':'finance'}).json()['approval_id']
            r=c.post(base+'/run',headers=h,json=req);self.assertEqual(r.status_code,200,r.text)
            j=r.json();self.assertEqual(len(j['candidates']),1);self.assertEqual(j['candidates'][0]['status'],'unfetched')
            self.assertFalse(j['followed_links']);self.assertEqual(j['candidates'][0]['url'],'https://find-and-update.company-information.service.gov.uk/company/12345678')
            self.assertNotEqual(c.post(base+'/run',headers=h,json=req).status_code,200)
            self.assertEqual(fetch.call_count,1)
