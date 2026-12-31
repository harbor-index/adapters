"""Synthetic diagnostics: do not rely on benchmark or model data."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

script=Path(__file__).resolve().parents[1]/"scripts/diagnose_parity_trial.py"
spec=importlib.util.spec_from_file_location("diagnose_parity_trial",script)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class DiagnosticTests(unittest.TestCase):
    def scenario(self, side, reasons, unchanged=False, tokens=20, invalid_manifest=False):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);trial=root/"trial";candidate=trial/"artifacts/app/solution.py"
            candidate.parent.mkdir(parents=True);(trial/"agent").mkdir()
            starter=root/"starter.py";starter.write_bytes(b"pass")
            candidate.write_bytes(b"pass" if unchanged else b"x=1")
            (trial/"result.json").write_text(json.dumps({"id":"abc","task_name":"fudanselab/classeval-0","config":{"verifier":{"disable":side=="original"}}}))
            (trial/"artifacts/manifest.json").write_text(json.dumps([{"source":"/app/solution.py","status":"error" if invalid_manifest else "ok"}]))
            (trial/"agent/opencode.txt").write_text("\n".join(json.dumps({"type":"step_finish","part":{"reason":reason,"tokens":{"output":tokens}}}) for reason in reasons))
            return module.diagnose(trial,starter,side,8192)
    def test_sides_same_gate(self):
        for side in ("original","harbor"):
            self.assertTrue(self.scenario(side,["stop"])["sanity_gate_pass"])
            self.assertFalse(self.scenario(side,["length"],tokens=8192)["sanity_gate_pass"])
            self.assertFalse(self.scenario(side,["length","stop"])["sanity_gate_pass"])
            self.assertTrue(self.scenario(side,["stop"],unchanged=True)["unchanged_starter"])
            self.assertFalse(self.scenario(side,["stop"],unchanged=True)["sanity_gate_pass"])
            self.assertFalse(self.scenario(side,[])["sanity_gate_pass"])
            self.assertFalse(self.scenario(side,["stop"],tokens=8193)["sanity_gate_pass"])
            with self.assertRaises(ValueError):
                self.scenario(side,["stop"],invalid_manifest=True)
