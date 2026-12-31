"""Check generation safety, fidelity and reward behavior with real upstream tasks."""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import tomllib
import unittest

from classeval.adapter import ClassEvalAdapter, FILES, checked_bytes, get_upstream

UPSTREAM_OVERRIDE = os.environ.get("CLASSEVAL_UPSTREAM")
ROOT = get_upstream(Path(UPSTREAM_OVERRIDE) if UPSTREAM_OVERRIDE else None)
RUNTIME = os.environ.get("CLASSEVAL_RUNTIME",sys.executable)

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.output=Path(self.temporary.name)/"tasks"

    def generate(self, **kwargs):
        return ClassEvalAdapter(self.output,upstream_dir=ROOT,**kwargs).run()

    def test_generated_task_excludes_host_python_cache_files(self):
        adapter = ClassEvalAdapter(self.output, upstream_dir=ROOT,
                                   task_ids=["ClassEval_1"])
        template = Path(self.temporary.name) / "template-with-cache"
        shutil.copytree(adapter.template, template)
        adapter.template = template
        cache = template / "tests/__pycache__"
        cache.mkdir(exist_ok=True)
        (cache / "grade.cpython-313.pyc").write_bytes(b"synthetic host cache")
        (template / "environment/stray.pyc").write_bytes(b"synthetic host cache")
        adapter.run()
        task = self.output / "classeval-1"
        self.assertFalse(any(p.name == "__pycache__" or p.suffix == ".pyc"
                             for p in task.rglob("*")))
        self.assertEqual((task / "tests/grade.py").read_bytes(),
                         (template / "tests/grade.py").read_bytes())
        self.assertEqual((task / "environment/Dockerfile").read_bytes(),
                         (template / "environment/Dockerfile").read_bytes())

    def test_fidelity_and_no_reference_or_tests_in_agent_environment(self):
        self.generate(task_ids=["ClassEval_1"])
        row=json.loads((ROOT/"data/ClassEval_data.json").read_text())[1]
        task=self.output/"classeval-1"
        self.assertEqual((task/"environment/solution.py").read_text(),row["skeleton"]+"\n")
        self.assertEqual((task/"tests/test_code.txt").read_text(),row["test"])
        self.assertEqual((task/"solution/solution.py").read_text(),row["solution_code"]+"\n")
        self.assertEqual({p.name for p in (task/"environment").iterdir()},
                         {"Dockerfile","requirements.txt","solution.py","install_nltk_data.py","nltk_resources.json"})
        config=tomllib.loads((task/"task.toml").read_text())
        self.assertEqual(config["task"]["name"],"fudanselab/classeval-1")
        self.assertTrue(config["task"]["authors"])
        self.assertEqual(config["artifacts"], ["/app/solution.py"])
        self.assertEqual(config["agent"]["network_mode"], "allowlist")
        self.assertEqual(config["agent"]["allowed_hosts"], [])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertEqual(config["verifier"]["environment"]["network_mode"], "no-network")
        self.assertIn("CC BY-NC 4.0", (task/"tests/DATA_LICENSE.txt").read_text())
        self.assertNotIn("DATA_LICENSE", (task/"environment/Dockerfile").read_text())
        verifier_image = (task/"tests/Dockerfile").read_text()
        self.assertIn("@sha256:", verifier_image)
        self.assertNotIn("COPY solution.py", verifier_image)
        for name in ("requirements.txt", "install_nltk_data.py", "nltk_resources.json"):
            self.assertEqual((task/"tests"/name).read_bytes(), (task/"environment"/name).read_bytes())
        instruction=(task/"instruction.md").read_text()
        self.assertIn(row["skeleton"],instruction)
        self.assertIn("Only /app/solution.py is collected for grading",instruction)
        self.assertNotIn("ClassEval skeleton", instruction)

    def test_verified_and_draft_parity_splits(self):
        self.assertEqual(len(ClassEvalAdapter(self.output, upstream_dir=ROOT).selected_rows()), 94)
        self.assertEqual(len(ClassEvalAdapter(self.output, upstream_dir=ROOT, split="full").selected_rows()), 100)
        expected = ["classeval-" + str(i) for i in (12, 52, 55, 70, 75, 77, 90, 94, 95)]
        self.assertEqual(self.generate(split="parity"), expected)

    def test_switching_split_rejects_stale_tasks_even_with_overwrite(self):
        self.generate(task_ids=["ClassEval_1", "ClassEval_17"], split="full")
        marker = self.output / "classeval-17" / "marker"
        marker.write_text("keep")
        with self.assertRaisesRegex(FileExistsError, "outside this selection"):
            self.generate(task_ids=["ClassEval_1"], overwrite=True)
        self.assertEqual(marker.read_text(), "keep")

    def test_draft_sample_reproduces_predeclared_quantile_selection(self):
        from classeval.adapter import PARITY_IDS
        caveats = {23,25,38,43,49,53,61,62,66,74,89,92,
                   18,39,44,46,57,67,81,82,96,40,5,22,35}
        pool = [r for r in ClassEvalAdapter(self.output, upstream_dir=ROOT).selected_rows()
                if int(r["task_id"].split("_")[-1]) not in caveats]
        pool.sort(key=lambda r:(len(r["test_classes"]), len(r["skeleton"]), int(r["task_id"].split("_")[-1])))
        self.assertEqual(len(pool), 69)
        self.assertEqual({pool[(2*i+1)*len(pool)//18]["task_id"] for i in range(9)}, PARITY_IDS)

    def test_parity_preflight_independent_inputs_match_without_model_calls(self):
        output = self.output.parent / "preflight"
        proc = subprocess.run(
            [sys.executable, "scripts/prepare_parity.py", "--upstream-dir", str(ROOT),
             "--output", str(output), "--agent-only-bridge"], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        manifest = json.loads((output/"manifest.json").read_text())
        self.assertEqual(manifest["task_count"], 9)
        self.assertEqual(manifest["planned_attempts"], 54)
        self.assertFalse(manifest["model_inference"])
        self.assertFalse(manifest["maintainer_approval"])
        self.assertTrue(manifest["draft_agent_only_bridge"])
        for bridge in (output/"original-agent-bridge").iterdir():
            self.assertEqual({p.name for p in bridge.iterdir()}, {"task.toml","instruction.md","environment"})
            self.assertEqual((bridge/"task.toml").read_bytes(), (output/"harbor"/bridge.name/"task.toml").read_bytes())
        for task in (output/"original").iterdir():
            self.assertEqual({p.name for p in task.iterdir()}, {"instruction.md","environment"})
            self.assertEqual((task/"environment/solution.py").read_bytes(),
                             (output/"harbor"/task.name/"environment/solution.py").read_bytes())

    def test_parity_score_comparison_checks_complete_samples_and_sem(self):
        import importlib.util
        from classeval.adapter import PARITY_IDS
        spec = importlib.util.spec_from_file_location("compare_parity", Path("scripts/compare_parity.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        records = [{"task_id": task, "reward": 1} for task in PARITY_IDS]
        self.assertEqual(module.score_set(records), 1.0)
        with self.assertRaises(ValueError):
            module.score_set(records[:-1])
        result = module.compare([0.5, 0.75, 1.0], [0.5, 0.5, 0.75])
        self.assertAlmostEqual(result["original_sample_sem"], 0.25/(3**0.5))
        self.assertTrue(result["run_ranges_overlap"])
        self.assertFalse(result["formal_parity_verified"])

    def test_collect_original_predictions_requires_independent_complete_artifacts(self):
        job=self.output.parent/"job"
        trial=job/"classeval-12__test"
        artifacts=trial/"artifacts/app"
        artifacts.mkdir(parents=True)
        artifact=artifacts/"solution.py"
        artifact.write_text("class BlackjackGame: pass\n")
        (artifacts.parent/"manifest.json").write_text(json.dumps([
            {"source":"/app/solution.py", "status":"ok"}
        ]))
        result={"task_name":"fudanselab/classeval-12","id":"synthetic-trial",
                "agent_info":{"name":"nop","version":"1.0.0"},
                "exception_info":None,"verifier_result":None,
                "config":{"agent":{"model_name":None},"verifier":{"disable":True}}}
        (trial/"result.json").write_text(json.dumps(result))
        for mode in ("ok","wrong_verifier","missing_artifact"):
            output=self.output.parent/mode
            if mode=="wrong_verifier":
                result["config"]["verifier"]["disable"]=False
                (trial/"result.json").write_text(json.dumps(result))
            elif mode=="missing_artifact":
                result["config"]["verifier"]["disable"]=True
                (trial/"result.json").write_text(json.dumps(result))
                artifact.unlink()
            proc = subprocess.run(
                [sys.executable, "scripts/collect_original_predictions.py", "--job", str(job),
                 "--output", str(output), "--task-ids", "ClassEval_12", "--agent", "nop",
                 "--agent-version", "1.0.0"], capture_output=True, text=True, timeout=30)
            if mode=="ok":
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads((output/"predictions.json").read_text())[0]["task_id"],"ClassEval_12")
            else:
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(output.exists())

    def test_verified_artifacts_preserve_fences_and_non_utf8_bytes(self):
        import hashlib
        import base64
        self.generate(task_ids=["ClassEval_12"])
        answer = (self.output/"classeval-12/solution/solution.py").read_bytes()
        # Both malformed file submissions should reach the same grader, not
        # raise a chat-input/provenance error. A valid PEP263 file can pass.
        samples = {
            "fence": (bytes([96])*3 + b"python\n"+answer+bytes([96])*3, 0),
            "invalid": (b"\xff\xfe", 0),
            "latin1": (b"# coding: latin-1\n# \xe9\n" + answer.decode("utf-8").encode("latin-1"), 1),
        }
        for name, (body, expected) in samples.items():
            with self.subTest(name=name):
                parent=self.output.parent/name
                trial=parent/"job/classeval-12__test"
                artifact=trial/"artifacts/app/solution.py"
                artifact.parent.mkdir(parents=True)
                artifact.write_bytes(body)
                (artifact.parent.parent/"manifest.json").write_text(json.dumps([
                    {"source":"/app/solution.py","status":"ok"}
                ]))
                row={"task_name":"fudanselab/classeval-12","id":"synthetic",
                     "agent_info":{"name":"nop","version":"1.0.0"},
                     "exception_info":{"exception_type":"AgentTimeoutError"},
                     "verifier_result":None,"reward_valid":False,
                     "config":{"agent":{"model_name":None},"verifier":{"disable":True}}}
                (trial/"result.json").write_text(json.dumps(row))
                result=subprocess.run([sys.executable,"scripts/collect_original_predictions.py",
                    "--job",str(trial.parent),"--output",str(parent/"collected"),
                    "--task-ids","ClassEval_12"],capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                predictions=json.loads((parent/"collected/predictions.json").read_text())
                manifest=json.loads((parent/"collected/generation_manifest.json").read_text())
                rec=predictions[0]
                restored=base64.b64decode(rec["predict_base64"]) if "predict_base64" in rec else rec["predict"][0].encode("utf-8")
                self.assertEqual(restored,body)
                self.assertEqual(manifest["tasks"]["ClassEval_12"]["solution_sha256"],hashlib.sha256(body).hexdigest())
                self.assertEqual(manifest["tasks"]["ClassEval_12"]["scored_agent_exception"],"AgentTimeoutError")
                prediction=parent/"collected/predictions.json"
                provenance=parent/"collected/generation_manifest.json"
                result=subprocess.run([sys.executable,"scripts/score_original.py","--predictions",str(prediction),
                    "--generation-manifest",str(provenance),"--upstream-dir",str(ROOT),
                    "--output-dir",str(parent/"scored"),"--task-ids","ClassEval_12",
                    "--backend","trusted-local","--python",RUNTIME],capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads((parent/"scored/summary.json").read_text())["class_pass_at_1"],expected)
                # API failure must not become a valid original result.
                row["exception_info"]={"exception_type":"ApiRateLimitError"}
                (trial/"result.json").write_text(json.dumps(row))
                result=subprocess.run([sys.executable,"scripts/collect_original_predictions.py",
                    "--job",str(trial.parent),"--output",str(parent/"infra"),
                    "--task-ids","ClassEval_12"],capture_output=True,text=True,timeout=30)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse((parent/"infra").exists())

    def test_harbor_comparison_accepts_only_valid_scored_agent_exceptions(self):
        import importlib.util
        from classeval.adapter import PARITY_IDS
        spec=importlib.util.spec_from_file_location("compare_parity",Path("scripts/compare_parity.py"))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        job=self.output.parent/"comparison"
        for task in PARITY_IDS:
            dest=job/task;dest.mkdir(parents=True)
            row={"task_name":"fudanselab/"+task.lower().replace("_","-"),
                 "exception_info":{"exception_type":"AgentTimeoutError"},
                 "reward_valid":True,"verifier_result":{"rewards":{"reward":0}}}
            (dest/"result.json").write_text(json.dumps(row))
        self.assertEqual(module.harbor_scores(job),0)
        f=next(job.glob("*/result.json"));row=json.loads(f.read_text())
        row["reward_valid"]=False;f.write_text(json.dumps(row))
        with self.assertRaises(ValueError):module.harbor_scores(job)
        row["reward_valid"]=True;row["exception_info"]={"exception_type":"ApiRateLimitError"};f.write_text(json.dumps(row))
        with self.assertRaises(ValueError):module.harbor_scores(job)

    def test_original_scorer_rejects_modified_generation_artifact(self):
        predictions=self.output.parent/"predictions.json"
        predictions.write_text(json.dumps([{"task_id":"ClassEval_1","predict":[""]}]))
        manifest=self.output.parent/"manifest.json"
        manifest.write_text(json.dumps({"kind":"independent-agent-only-file-artifact-collection",
                                        "verifier_disabled":True,"tasks":{"ClassEval_1":{"solution_sha256":"wrong"}}}))
        proc = subprocess.run(
            [sys.executable,"scripts/score_original.py","--predictions",str(predictions),
             "--generation-manifest",str(manifest),"--upstream-dir",str(ROOT),
             "--task-ids","ClassEval_1","--output-dir",str(self.output)],
            capture_output=True,text=True,timeout=30)
        self.assertEqual(proc.returncode,2,proc.stderr)
        self.assertIn("Generation artifact hash mismatch",proc.stderr)
        self.assertFalse(self.output.exists())

    def test_wrong_task_ids_cannot_write_outside_dataset(self):
        with self.assertRaises(ValueError):
            self.generate(task_ids=["../../escaped"])
        self.assertFalse((self.output.parent/"escaped").exists())

    def test_existing_task_is_preserved_without_overwrite(self):
        self.generate(task_ids=["ClassEval_1"])
        marker=self.output/"classeval-1"/"marker"
        marker.write_text("keep")
        with self.assertRaises(FileExistsError):
            self.generate(task_ids=["ClassEval_1"])
        self.assertEqual(marker.read_text(),"keep")

    def test_upstream_checksum_rejects_corruption(self):
        path=Path(self.temporary.name)/"corrupt"
        path.write_text("corrupt")
        with self.assertRaises(ValueError):
            checked_bytes(path,FILES["data/ClassEval_data.json"])

    def test_verified_excludes_documented_failures(self):
        with self.assertRaises(ValueError):
            self.generate(task_ids=["ClassEval_17"])
        self.generate(task_ids=["ClassEval_17"],split="full")
        self.assertTrue((self.output/"classeval-17"/"task.toml").exists())

    def test_task_names_are_stable_across_generation_order(self):
        first=self.generate(task_ids=["ClassEval_9","ClassEval_1"])
        second=self.generate(task_ids=["ClassEval_1","ClassEval_9"],overwrite=True)
        self.assertEqual(first,second)

    def test_oracle_passes_and_wrong_or_missing_answer_gets_zero(self):
        self.generate(task_ids=["ClassEval_1"])
        task=self.output/"classeval-1"
        wrong=Path(self.temporary.name)/"wrong.py"
        wrong.write_text("class AreaCalculator: pass\n")
        blank=Path(self.temporary.name)/"blank.py"
        blank.write_text("")
        invalid=Path(self.temporary.name)/"invalid.py"
        invalid.write_text("class broken")
        for label,candidate,expected in [
            ("oracle",task/"solution/solution.py",1),
            ("wrong",wrong,0),
            ("blank",blank,0),
            ("invalid",invalid,0),
            ("missing",Path(self.temporary.name)/"missing.py",0),
        ]:
            output=Path(self.temporary.name)/label
            process=subprocess.run([RUNTIME,str(task/"tests/grade.py"),"--candidate",str(candidate),"--tests-dir",str(task/"tests"),"--output-dir",str(output)],capture_output=True,text=True,timeout=30)
            result=json.loads((output/"details.json").read_text())
            self.assertEqual(result["reward"],expected,(label,process.stderr,result))
            self.assertEqual(process.returncode,0)
            self.assertEqual(int((output/"reward.txt").read_text()),expected)

    def test_offline_oracle_retains_original_reference(self):
        self.generate(task_ids=["ClassEval_52"])
        solution = self.output / "classeval-52" / "solution"
        raw = (solution / "solution.py").read_text()
        prepared = (solution / "offline_oracle.py").read_text()
        self.assertEqual(
            [line for line in raw.splitlines() if not line.startswith("nltk.download(")],
            prepared.splitlines(),
        )
        self.assertEqual(raw.count("nltk.download("), 3)

    def test_valid_module_source_is_kept_intact(self):
        self.generate(task_ids=["ClassEval_1"])
        task = self.output / "classeval-1"
        original = (task / "solution/solution.py").read_text()
        prefix = (
            '"""Documentation with a fenced example.\n'
            '```python\nexample = 1\n```\n"""\n'
            'from __future__ import annotations\n'
            'from typing import (\n    List,\n)\n'
            '_BASES = [object]\n'
            'def _base() -> List[type]:\n    return _BASES\n\n'
        )
        self.assertIn("class AreaCalculator:", original)
        candidate = self.output / "complete.py"
        candidate.write_text(prefix + original.replace(
            "class AreaCalculator:", "class AreaCalculator(*_base()):", 1
        ))
        output = self.output / "complete-grade"
        process = subprocess.run(
            [RUNTIME, str(task / "tests/grade.py"), "--candidate", str(candidate),
             "--tests-dir", str(task / "tests"), "--output-dir", str(output)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual((output / "reward.txt").read_text(), "1\n")

    def test_local_verification_selects_offline_oracle_only_when_present(self):
        self.generate(task_ids=["ClassEval_1", "ClassEval_52"])
        # Use a probe grader to test the CLI routing independently of NLTK.
        for task in self.output.iterdir():
            (task / "tests/grade.py").write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "candidate = Path(sys.argv[2])\n"
                "output = Path(sys.argv[6]) / 'details.json'\n"
                "output.write_text(json.dumps(dict(reward=1, candidate=str(candidate))))\n"
            )
        for mode, expected in {
            "oracle": ["solution/solution.py", "solution/offline_oracle.py"],
            "starter": ["environment/solution.py", "environment/solution.py"],
        }.items():
            output = self.output.parent / mode
            proc = subprocess.run(
                [sys.executable, "scripts/verify_generated.py", "--dataset", str(self.output),
                 "--output", str(output), "--candidate", mode],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            results = json.loads((output / "summary.json").read_text())["results"]
            self.assertEqual(
                [str(Path(row["candidate"]).relative_to((self.output / row["task"]).resolve())) for row in results],
                expected,
            )

    def test_local_verification_does_not_turn_infra_failures_into_zero_rewards(self):
        self.generate(task_ids=["ClassEval_1"])
        (self.output/"classeval-1/tests/grade.py").write_text("raise RuntimeError('missing trusted input')")
        output = self.output.parent/"failed-local"
        proc = subprocess.run(
            [sys.executable, "scripts/verify_generated.py", "--dataset", str(self.output),
             "--output", str(output), "--candidate", "starter"],
             capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads((output/"summary.json").read_text())
        self.assertEqual(result["unscored"], 1)
        self.assertIsNone(result["results"][0]["reward"])

    def test_rescoring_requires_file_contents_and_preserves_docstring_fences(self):
        self.generate(task_ids=["ClassEval_1"])
        answer = (self.output / "classeval-1/solution/solution.py").read_text()
        predictions = self.output.parent / "predictions.json"
        for mode, source in {
            "file": '\x22\x22\x22Example:\n```python\nvalue = 1\n```\n\x22\x22\x22\n' + answer,
            "chat": "```python\n" + answer + "\n```",
        }.items():
            output = self.output.parent / mode
            predictions.write_text(json.dumps([{"task_id": "ClassEval_1", "predict": [source]}]))
            proc = subprocess.run(
                [sys.executable, "scripts/score_original.py", "--predictions", str(predictions),
                 "--upstream-dir", str(ROOT), "--output-dir", str(output), "--backend", "trusted-local", "--python", RUNTIME, "--task-ids", "ClassEval_1"],
                capture_output=True, text=True, timeout=30,
            )
            if mode == "chat":
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("not a Markdown-fenced chat response", proc.stderr)
                self.assertFalse(output.exists())
            else:
                self.assertEqual(proc.returncode, 0, proc.stderr)
                summary = json.loads((output / "summary.json").read_text())
                self.assertEqual(summary["class_pass_at_1"], 1)
                self.assertFalse(summary["original_agent_run"])

    def test_rescoring_rejects_incomplete_expected_set(self):
        predictions = self.output.parent / "predictions.json"
        predictions.write_text(json.dumps([{"task_id":"ClassEval_1", "predict":[""]}]))
        output = self.output.parent / "incomplete"
        proc = subprocess.run(
            [sys.executable, "scripts/score_original.py", "--predictions", str(predictions),
             "--upstream-dir", str(ROOT), "--output-dir", str(output), "--python", RUNTIME,
             "--task-ids", "ClassEval_1", "ClassEval_2"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("Prediction task set mismatch", proc.stderr)
        self.assertIn("ClassEval_2", proc.stderr)
        self.assertFalse(output.exists())

    def test_worker_process_exit_does_not_look_like_infrastructure_failure(self):
        self.generate(task_ids=["ClassEval_1"])
        task = self.output / "classeval-1"
        for returncode in (0, 23):
            candidate = self.output.parent / f"exit-{returncode}.py"
            candidate.write_text(f"import os; os._exit({returncode})")
            output = self.output.parent / f"exit-{returncode}"
            proc = subprocess.run(
                [RUNTIME, str(task/"tests/grade.py"), "--candidate", str(candidate),
                 "--tests-dir", str(task/"tests"), "--output-dir", str(output)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((output/"reward.txt").read_text(), "0\n")
            result = json.loads((output/"details.json").read_text())
            self.assertIn(result["candidate_status"], {"worker_crash", "worker_no_valid_report"})

    def test_upstream_timeout_is_distinguished_from_other_zero_test_outcomes(self):
        self.generate(task_ids=["ClassEval_1"])
        task = self.output / "classeval-1"
        row_path = task/"tests/task_data.json"
        row = json.loads(row_path.read_text())
        row["test_classes"] = row["test_classes"][:1]
        row_path.write_text(json.dumps(row))
        candidate = self.output.parent/"slow.py"
        candidate.write_text("import time; time.sleep(20)")
        output = self.output.parent/"slow"
        proc = subprocess.run(
            [RUNTIME, str(task/"tests/grade.py"), "--candidate", str(candidate),
             "--tests-dir", str(task/"tests"), "--output-dir", str(output)],
            capture_output=True, text=True, timeout=40,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads((output/"details.json").read_text())
        self.assertEqual(result["reward"], 0)
        self.assertEqual(result["timeout_classes"], row["test_classes"])
        self.assertEqual(result["tests_run"], 0)

    def test_verifier_failures_do_not_write_reward(self):
        for file in ("task_data.json", "test_code.txt", "upstream/test_pipeline.py"):
            self.generate(task_ids=["ClassEval_1"],overwrite=True)
            task=self.output/"classeval-1"
            (task/"tests"/file).unlink()
            output=Path(self.temporary.name)/"failed"
            output.mkdir(exist_ok=True)
            (output/"reward.txt").write_text("0\n")
            process=subprocess.run([RUNTIME,str(task/"tests/grade.py"),
                "--candidate",str(self.output/"missing.py"),"--tests-dir",str(task/"tests"),
                "--output-dir",str(output)],capture_output=True,text=True,timeout=30)
            self.assertNotEqual(process.returncode,0)
            self.assertFalse((output/"reward.txt").exists())

if __name__=="__main__":
    unittest.main()
