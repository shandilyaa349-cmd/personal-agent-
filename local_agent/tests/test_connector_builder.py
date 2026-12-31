
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
class ManifestBuilderTests(unittest.TestCase):
    def test_review_install_test_disable_restart(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);app=create_app(root);h={"Authorization":"Bearer "+app.state.engine.token};c=TestClient(app)
            draft={"connector_id":"reviewed-public","owner":"example","repo":"demo","operations":["metadata","issues"]}
            self.assertEqual(c.post("/api/connector-builder/review",headers=h,json={**draft,"url":"https://evil.invalid"}).status_code,400)
            p=c.post("/api/connector-builder/review",headers=h,json=draft).json()
            self.assertFalse(p["installed"]);self.assertEqual(p["manifest"]["auth"]["type"],"none")
            c.post("/api/connector-builder/install",headers=h,json={"draft":draft,"approval_id":p["approval_id"],"confirm":True}).raise_for_status()
            self.assertEqual(c.post("/api/connector-builder/install",headers=h,json={"draft":draft,"approval_id":p["approval_id"],"confirm":True}).status_code,403)
            self.assertEqual(c.get("/api/connector-builder",headers=h).json()["connectors"][0]["health"]["state"],"not_tested")
            base="/api/connector-builder/reviewed-public"
            self.assertEqual(c.post(base+"/test/preview",headers=h,json={"operation":"pulls"}).status_code,403)
            before=c.post(base+"/test/preview",headers=h,json={"operation":"metadata"}).json()
            with patch("local_agent.github_readonly.GitHubRepositoryReader.read_public_metadata",return_value={"source":"https://api.github.com/repos/example/demo","authorization":"public_no_credential"}) as mocked:
                result=c.post(base+"/test",headers=h,json={"operation":"metadata","approval_id":before["approval_id"],"confirm":True})
                self.assertEqual(result.status_code,200,result.text);mocked.assert_called_once()
                self.assertEqual(result.json()["receipt"]["status"],"actual_read_verified") # adapter fixture, not actual network
            reread=TestClient(create_app(root)).get("/api/connector-builder",headers=h).json()["connectors"][0]
            self.assertEqual(reread["test_count"],1)
            self.assertEqual(reread["health"]["state"],"last_operation_receipt_available")
            self.assertFalse(reread["health"]["all_operations_verified"])
            preview=c.post(base+"/test/preview",headers=h,json={"operation":"metadata"}).json()
            c.post(base+"/disable",headers=h,json={"confirm":True}).raise_for_status()
            self.assertEqual(c.post(base+"/test",headers=h,json={"operation":"metadata","approval_id":preview["approval_id"],"confirm":True}).status_code,403)
