"""Actual authenticated HTTP and source-pinned stdio permission-revocation acceptance."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path


from local_agent.app import create_app
from local_agent.tests.test_auth_monitor import loopback
from local_agent.tests.test_mcp_manifest import DRAFT, BASE, approved, install, health_enable


class ReviewedMcpPermissionTests(unittest.TestCase):
    def test_actual_exact_revoke_blocks_prior_reads_and_stale_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            app = create_app(root)
            headers = {"Authorization": "Bearer " + app.state.engine.token}
            with loopback(app) as client:
                self.assertEqual(client.get(BASE).status_code, 401)
                client.headers.update(headers)
                row = install(client, {**DRAFT, "allowed_tools": ["record_read"]})
                path = BASE + "/" + row["id"]
                _, enabled = health_enable(client, row["id"])
                self.assertTrue(enabled["enabled"])
                inventory = client.get(BASE).json()["connectors"][0]
                self.assertEqual(inventory["record_ids"], ["alpha", "beta"])
                self.assertEqual([t["name"] for t in inventory["tools"]], ["record_read"])
                self.assertNotIn(DRAFT["records"][0]["text"], json.dumps(inventory))

                cmd = {"name": "record_read", "arguments": {"id": "beta"}}
                actual = client.post(path+"/call",json={**cmd,**approved(client.post(path+"/call/preview",json=cmd))})
                actual.raise_for_status()
                self.assertEqual(actual.json()["structuredContent"]["text"], DRAFT["records"][1]["text"])
                pending_read = approved(client.post(path+"/call/preview",json=cmd))
                rev = client.post(path+"/disable/preview")
                rev.raise_for_status()
                result = rev.json()
                exact = result["exact"]
                descriptor = result["review_descriptor"]
                canonical = json.dumps(exact,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
                self.assertEqual(descriptor["scope"], "local:mcp.disable")
                self.assertEqual(descriptor["payload_sha256"],hashlib.sha256(canonical).hexdigest())
                self.assertTrue(descriptor["one_use"])
                self.assertEqual(descriptor["expires_in_seconds"],120)
                self.assertEqual(exact["state_revision"],enabled["state_revision"])
                self.assertEqual(exact["digest"],enabled["digest"])
                self.assertEqual(exact["record_ids"],["alpha","beta"])
                self.assertEqual(exact["tool_names"],["record_read"])
                self.assertTrue(client.get(BASE).json()["connectors"][0]["enabled"])
                ticket = approved(rev)
                self.assertEqual(client.post(path+"/disable/reviewed",json={**ticket,"confirm":False}).status_code,409)
                self.assertEqual(client.post(path+"/disable/reviewed",json={"confirm":True}).status_code,400)
                self.assertEqual(client.post(path+"/disable/reviewed",json={**ticket,"approval_id":"a"*43}).status_code,403)
                disable = client.post(path+"/disable/reviewed",json=ticket)
                disable.raise_for_status()
                self.assertFalse(disable.json()["enabled"])
                self.assertEqual(disable.json()["state_revision"],exact["state_revision"]+1)
                self.assertEqual(client.post(path+"/call",json={**cmd,**pending_read}).status_code,403)
                self.assertEqual(client.post(path+"/enable/preview").status_code,409)
                self.assertEqual(client.post(path+"/disable/reviewed",json=ticket).status_code,409)
                # Fresh health and enable are required; replay cannot disable a new revision.
                _, enabled_again = health_enable(client,row["id"])
                self.assertTrue(enabled_again["enabled"])
                self.assertEqual(client.post(path+"/disable/reviewed",json=ticket).status_code,403)
                stale = approved(client.post(path+"/disable/preview"))
                client.post(path+"/disable",json={"confirm":True}).raise_for_status()
                health_enable(client,row["id"])
                self.assertEqual(client.post(path+"/disable/reviewed",json=stale).status_code,403)
                self.assertTrue(client.get(BASE).json()["connectors"][0]["enabled"])
                # STOP invalidates the review. Immediate restrictive revocation remains usable.
                stopped = approved(client.post(path+"/disable/preview"))
                client.post("/api/stop",json={}).raise_for_status()
                self.assertEqual(client.post(path+"/disable/reviewed",json=stopped).status_code,409)
                client.post(path+"/disable",json={"confirm":True}).raise_for_status()
                client.post("/api/resume",json={}).raise_for_status()
                self.assertFalse(client.get(BASE).json()["connectors"][0]["enabled"])
                self.assertEqual(client.post(path+"/call/preview",json=cmd).status_code,403)
            with loopback(create_app(root)) as client:
                persisted=client.get(BASE,headers=headers).json()["connectors"][0]
                self.assertFalse(persisted["enabled"])
                self.assertEqual(persisted["call_count"],1)
                self.assertEqual(client.post(path+"/enable/preview",headers=headers).status_code,409)


if __name__ == "__main__":
    unittest.main()
