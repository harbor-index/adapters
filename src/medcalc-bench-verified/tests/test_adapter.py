import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from medcalc_bench_verified.adapter import MedCalcBenchVerifiedAdapter, upstream_prompt
from medcalc_bench_verified.source import load_source
from medcalc_bench_verified.grading import load_scorer, score_answer, numeric_eval
from medcalc_bench_verified.parity import sample_calculator_ids


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = load_source(Path.home()/".cache"/"harbor-medcalc")
        cls.rows = list(csv.DictReader(io.StringIO(cls.sources["datasets/test_data.csv"].read_text())))
        src = cls.sources["evaluation/evaluate.py"].read_text()
        cls.safe, cls.original = staticmethod(load_scorer(src)), staticmethod(load_scorer(src, restricted=False))

    def test_all_gold_and_wrong_answers(self):
        for row in self.rows:
            with self.subTest(row=row["Row Number"]):
                self.assertEqual(score_answer(row["Ground Truth Answer"], row, self.safe), 1)
                self.assertEqual(score_answer("not an answer", row, self.safe), 0)
                self.assertEqual(score_answer(row["Ground Truth Answer"], row, self.safe),
                                 score_answer(row["Ground Truth Answer"], row, self.original))

    def test_numeric_boundaries_and_original_rounding(self):
        count = 0
        for row in self.rows:
            if row["Output Type"] == "decimal":
                for answer in [row["Lower Limit"], row["Upper Limit"],
                               str(float(row["Lower Limit"])-1), str(float(row["Upper Limit"])+1)]:
                    self.assertEqual(score_answer(answer, row, self.safe), score_answer(answer, row, self.original))
                    count += 1
        row = next(r for r in self.rows if r["Calculator ID"] == "4")
        for answer in ["2.5", "3.5", "7/2", "-2.5"]:
            self.assertEqual(score_answer(answer, row, self.safe), score_answer(answer, row, self.original))
        self.assertEqual(count, 2720)

    def test_no_code_execution(self):
        for text in ["__import__('os').system('false')", "float('nan')", "(1).__class__", "True", "9**9999999"]:
            with self.subTest(text=text), self.assertRaises((ValueError, SyntaxError)):
                numeric_eval(text)

    def test_reject_sequences_before_evaluation(self):
        row = next(r for r in self.rows if r["Calculator ID"] == "4")
        for text in ["'1' * 3", "3 * b'1'", "(1, 2) * 3", "3 * (1,)", "((1,), 2)", "True + 1"]:
            with self.subTest(text=text), patch("medcalc_bench_verified.grading.eval", create=True) as evaluate:
                self.assertEqual(score_answer(text, row, self.safe), 0)
                evaluate.assert_not_called()
        self.assertEqual(numeric_eval("(1 + 2, 4 / 2)"), (3, 2))
        self.assertEqual(numeric_eval("3 * (1 + 2)"), 9)

    def test_phase_network_policy(self):
        from harbor.models.task.config import TaskConfig
        from harbor.models.trial.config import AgentConfig, EnvironmentConfig
        from harbor.trial.network_policy import resolve_trial_network_plan

        with tempfile.TemporaryDirectory() as folder:
            task, = MedCalcBenchVerifiedAdapter(folder, limit=1).run()
            config = TaskConfig.model_validate_toml((task / "task.toml").read_text())
        for hosts in ([], ["inference.example"]):
            plan = resolve_trial_network_plan(
                config, AgentConfig(name="codex", extra_allowed_hosts=hosts),
                EnvironmentConfig(), None, verifier_mode=config.verifier.environment_mode,
            )
            self.assertEqual(plan.agent_env_baseline.network_mode.value, "public")
            self.assertEqual(plan.agent_phase.network_mode.value, "allowlist")
            self.assertEqual(plan.agent_phase.allowed_hosts, hosts)
            self.assertEqual(plan.verifier_env_baseline.network_mode.value, "no-network")
            self.assertEqual(plan.verifier_phase, plan.verifier_env_baseline)

    def test_full_generation_and_schema(self):
        from harbor.models.task.config import TaskConfig
        with tempfile.TemporaryDirectory() as folder:
            paths = MedCalcBenchVerifiedAdapter(Path(folder)).run()
            self.assertEqual(len(paths), 1100)
            names = set()
            for path in paths:
                config = TaskConfig.model_validate_toml((path/"task.toml").read_text())
                names.add(config.task.name)
                self.assertEqual(config.verifier.environment_mode.value, "separate")
                self.assertEqual(list((path/"environment").iterdir()), [path/"environment/Dockerfile"])
                self.assertNotIn("Ground Truth", (path/"instruction.md").read_text())
                self.assertNotIn("github.com", (path/"instruction.md").read_text())
                self.assertTrue((path/"solution/answer.txt").exists())
                self.assertTrue((path/"tests/gold.json").exists())
                self.assertTrue((path/"tests/Dockerfile").is_file())
                self.assertIn("COPY . /tests/", (path/"tests/Dockerfile").read_text())
                self.assertFalse(list(path.rglob("__pycache__")))
            self.assertEqual(len(names), 1100)

    def test_parity_split_matches_the_frozen_formal_cohort(self):
        expected = {f"case-{row_id}" for row_id in sample_calculator_ids(self.rows, 1331887535)}
        with tempfile.TemporaryDirectory() as folder:
            paths = MedCalcBenchVerifiedAdapter(Path(folder), split="parity").run()
        self.assertEqual({path.name for path in paths}, expected)

    def test_selection_and_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            args = dict(output_dir=folder, limit=1)
            paths = MedCalcBenchVerifiedAdapter(**args).run()
            with self.assertRaises(FileExistsError):
                MedCalcBenchVerifiedAdapter(**args).run()
            self.assertEqual(paths, MedCalcBenchVerifiedAdapter(**args, overwrite=True).run())
            with self.assertRaises(ValueError):
                MedCalcBenchVerifiedAdapter(folder, task_ids=["../bad"]).run()

    def test_prompt_and_date_semantics(self):
        text = self.sources["evaluation/generate_code_prompt.py"].read_text()
        prompt = upstream_prompt(text, self.rows[0])
        self.assertIn(self.rows[0]["Patient Note"], prompt)
        self.assertIn(self.rows[0]["Question"], prompt)
        self.assertIn("Do not perform any computations yourself", prompt)
        row = next(r for r in self.rows if r["Output Type"] == "date")
        for answer in [row["Ground Truth Answer"], "1/1/1900", "2026-11-18"]:
            self.assertEqual(score_answer(answer, row, self.safe), score_answer(answer, row, self.original))


if __name__ == "__main__":
    unittest.main()
