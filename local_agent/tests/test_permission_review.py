"""Real HTTP permission acceptance on disposable data, no external calls."""
import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from local_agent.app import create_app
from local_agent.tests.test_auth_monitor import loopback
from local_agent.mcp_local import OwnerReview


class PermissionReviewTests(unittest.TestCase):
    def test_actual_http_skill_scope_descriptor_disable_and_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            h = {"Authorization":"Bearer "+app.state.engine.token}
            manifest = {"schema_version":1,"skill_id":"scope-test","version":"1.0.0",
                        "title":"Synthetic scope","description":"Create a safe local note","steps":["note"]}
            base = "/api/custom-skills"
            with loopback(app) as client:
                self.assertEqual(client.get(base).status_code,401)
                review = client.post(base+"/review",headers=h,json=manifest)
                self.assertEqual(review.status_code,200,review.text)
                proposal = review.json()
                descriptor = proposal["review_descriptor"]
                canon = json.dumps(manifest,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
                self.assertEqual(descriptor["payload_sha256"],hashlib.sha256(canon).hexdigest())
                self.assertEqual(descriptor["canonical_payload_bytes"],len(canon))
                self.assertTrue(descriptor["one_use"])
                self.assertEqual(descriptor["expires_in_seconds"],120)
                self.assertIsNotNone(datetime.fromisoformat(descriptor["expires_at"]).tzinfo)
                self.assertNotIn(proposal["approval_id"],json.dumps(descriptor))
                self.assertNotIn(manifest["description"],json.dumps(descriptor))
                payload={"manifest":manifest,"approval_id":proposal["approval_id"],"confirm":True}
                client.post(base+"/import",headers=h,json=payload).raise_for_status()
                self.assertTrue(client.get(base,headers=h).json()["skills"][0]["enabled"])
                path=base+"/scope-test/1.0.0/state"
                revoke=client.post(path+"/review",headers=h,json={"enabled":False}).json()
                self.assertTrue(revoke["target"]["previous"])
                self.assertFalse(revoke["target"]["enabled"])
                self.assertEqual(revoke["review_descriptor"]["scope"],"local:declarative-skill.state")
                req={"approval_id":revoke["approval_id"],"enabled":False,"confirm":True}
                self.assertEqual(client.post(path+"/apply",headers=h,json={**req,"enabled":True}).status_code,403)
                client.post(path+"/apply",headers=h,json=req).raise_for_status()
                self.assertFalse(client.get(base,headers=h).json()["skills"][0]["enabled"])
                self.assertEqual(client.post(path+"/apply",headers=h,json=req).status_code,403)
                audit=client.get("/api/audit/journal",headers=h).json()
                self.assertTrue(audit["valid"])
            with loopback(create_app(Path(folder))) as client:
                rows=client.get(base,headers=h).json()["skills"]
                self.assertFalse(rows[0]["enabled"])

    def test_descriptor_cannot_extend_monotonic_expiry(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            review=OwnerReview(app.state.engine)
            with patch("local_agent.mcp_local.time.monotonic",return_value=100.0):
                receipt=review.issue("local:test",{"target":"synthetic"})
            with patch("local_agent.mcp_local.time.monotonic",return_value=221.0):
                with self.assertRaisesRegex(Exception,"expired"):
                    review.consume(receipt["approval_id"],"local:test",{"target":"synthetic"},True)
