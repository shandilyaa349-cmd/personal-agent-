import tempfile,time,unittest
from pathlib import Path
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore
class RetryAcceptance(unittest.TestCase):
 def test_actual_missing_artifact_backoff_reopen_failed_receipt_and_idempotency(self):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp).resolve()
        app=create_app(root);store=ObjectiveStore(app.state.engine,app)
        stages=[{"id":"verify","role":"verification","args":{"artifact_id":"f"*32},"depends_on":[]},
                {"id":"dependent","role":"document","args":{"kind":"note","text":"This must not be written"},"depends_on":["verify"]}]
        first=store.create("Actual missing artifact",stages,idem="retry-proof")
        rid=first["id"];store.approve(rid,first["plan_hash"]);store.tick()
        queued=store.get(rid)
        self.assertEqual(queued["steps"][0]["state"],"retry")
        self.assertEqual(queued["steps"][0]["attempts"],1)
        store.tick() # real backoff prevents another premature attempt
        self.assertEqual(store.get(rid)["steps"][0]["attempts"],1)
        second_app=create_app(root);second=ObjectiveStore(second_app.state.engine,second_app)
        self.assertEqual(second.create("Actual missing artifact",stages,idem="retry-proof")["id"],rid)
        self.assertEqual(second.get(rid)["steps"][0]["state"],"retry")
        time.sleep(1.12)
        second.tick()
        result=second.get(rid)
        self.assertEqual(result["state"],"failed")
        self.assertEqual(result["steps"][0]["attempts"],2)
        self.assertEqual(result["steps"][0]["state"],"failed")
        self.assertIn("error",result["steps"][0]["result"])
        self.assertEqual(result["steps"][1]["state"],"cancelled")
        self.assertEqual(len(second.list()["objectives"]),1)
        self.assertEqual(list((root/"notes").glob("*.txt")),[])
