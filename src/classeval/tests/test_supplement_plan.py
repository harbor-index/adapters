"""Offline, synthetic checks of the unexecuted supplemental config generator."""
from __future__ import annotations
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/"scripts/prepare_supplement_configs.py"
spec=importlib.util.spec_from_file_location("prepare_supplement_configs",SCRIPT)
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SupplementPlanTests(unittest.TestCase):
    def test_all_portable_configs_match_predeclared_schedule(self):
        plan=json.loads(module.PLAN.read_text())
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)/"configs"
            manifest=module.generate(root)
            self.assertEqual(manifest["generated_slot_configs"],708)
            self.assertEqual(manifest["logical_config_alternatives"],12)
            self.assertEqual(len(manifest["files_sha256"]),720)
            self.assertEqual(len(manifest["offline_tools_sha256"]),4)
            self.assertEqual(manifest["inference_calls"],0)
            self.assertFalse((root/"future-jobs").exists())
            for name,scenario in plan["scenarios"].items():
                seen=set()
                for slot in scenario["slot_order"]:
                    r,side,task=slot.split(":")
                    taskname=task.lower().replace("_","-")
                    job=f"supplement-{name}-{side}-r{r}-{taskname}"
                    path=root/name/"slot-configs"/f"{job}.yaml"
                    conf=json.loads(path.read_text())
                    self.assertEqual(conf["job_name"],job)
                    self.assertEqual(conf["n_attempts"],1)
                    self.assertEqual(conf["datasets"][0]["task_names"],[taskname])
                    self.assertEqual(conf["verifier"]["disable"],side=="original")
                    self.assertEqual(conf["agents"][0]["base_url"],"http://127.0.0.1:1/v1")
                    self.assertFalse(Path(conf["datasets"][0]["path"]).is_absolute())
                    self.assertNotIn(job,seen)
                    seen.add(job)
                self.assertEqual(len(seen),scenario["valid_slots"])
            for rel,digest in {**manifest["files_sha256"], **manifest["offline_tools_sha256"]}.items():
                self.assertEqual(hashlib.sha256((root/rel).read_bytes()).hexdigest(),digest)
            with self.assertRaises(FileExistsError):
                module.generate(root)

    def test_fail_closed_plan_and_relative_inputs(self):
        plan=json.loads(module.PLAN.read_text())
        module.validate_plan(plan)
        for mutation in ("duplicate_slot","tampered_cap_flag","altered_sample"):
            bad=copy.deepcopy(plan)
            if mutation=="duplicate_slot":
                bad["scenarios"]["full94"]["slot_order"][0]=bad["scenarios"]["full94"]["slot_order"][1]
            elif mutation=="tampered_cap_flag":
                bad["settings"]["proposed_cap_enforced"]=True
            else:
                bad["scenarios"]["fallback24"]["task_ids"][0]="ClassEval_0"
            with self.assertRaises(ValueError):
                module.validate_plan(bad)
        for value in ("/private/path","../escape","C:/private/path",""):
            with self.assertRaises(ValueError):
                module.relative_root(value)
