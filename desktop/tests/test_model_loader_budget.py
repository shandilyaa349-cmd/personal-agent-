import unittest
from desktop.launch_local_ai import model_budget
class ModelBudgetTests(unittest.TestCase):
    def test_refuses_low_unknown_memory(self):
        for n in (None,0,1024**3):
            with self.assertRaises(RuntimeError):model_budget({"available_bytes":n})
    def test_bounded_low_and_balanced_models(self):
        self.assertEqual(model_budget({"available_bytes":2*1024**3})["threads"],2)
        self.assertEqual(model_budget({"available_bytes":2*1024**3})["context"],768)
        self.assertEqual(model_budget({"available_bytes":4*1024**3})["threads"],4)
