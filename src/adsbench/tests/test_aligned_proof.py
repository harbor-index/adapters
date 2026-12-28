import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path


def _load_ads_shared():
    path = Path(__file__).resolve().parents[1] / "parity" / "aligned" / "ads_shared.py"
    spec = importlib.util.spec_from_file_location("ads_shared_test_mod", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class TestAlignedProofRecording(unittest.TestCase):
    def test_two_tasks_single_file_path_creates_parent_and_retains_both(self):
        ads_shared = _load_ads_shared()
        with tempfile.TemporaryDirectory() as tmp:
            proof_path = Path(tmp) / "nested" / "proof.json"
            old = os.environ.get("ADS_PROOF")
            os.environ["ADS_PROOF"] = str(proof_path)
            try:
                p1 = ads_shared.record('{"task": "T01", "uid": 1000}')
                p2 = ads_shared.record('{"task": "T02", "uid": 1000}')
            finally:
                if old is None:
                    os.environ.pop("ADS_PROOF", None)
                else:
                    os.environ["ADS_PROOF"] = old

            self.assertEqual(p1["task"], "T01")
            self.assertEqual(p2["task"], "T02")
            saved = sorted(proof_path.parent.glob("*.json"))
            self.assertEqual([p.name for p in saved], ["proof-2.json", "proof.json"])
            self.assertEqual(json.loads((proof_path.parent / "proof.json").read_text())["task"], "T01")
            self.assertEqual(json.loads((proof_path.parent / "proof-2.json").read_text())["task"], "T02")

    def test_two_tasks_directory_path_retains_numbered_proofs(self):
        ads_shared = _load_ads_shared()
        with tempfile.TemporaryDirectory() as tmp:
            proof_dir = Path(tmp) / "proofs" / "harbor"
            old = os.environ.get("ADS_PROOF")
            os.environ["ADS_PROOF"] = str(proof_dir)
            try:
                ads_shared.record('{"task": "T01", "uid": 1000}')
                ads_shared.record('{"task": "T02", "uid": 1000}')
            finally:
                if old is None:
                    os.environ.pop("ADS_PROOF", None)
                else:
                    os.environ["ADS_PROOF"] = old

            saved = sorted(proof_dir.glob("*.json"))
            self.assertEqual([p.name for p in saved], ["proof-001.json", "proof-002.json"])
            self.assertEqual(json.loads(saved[0].read_text())["task"], "T01")
            self.assertEqual(json.loads(saved[1].read_text())["task"], "T02")
