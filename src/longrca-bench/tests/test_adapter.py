"""Run with uv run python -m unittest discover -s tests."""

import json
import runpy
import sys
import tempfile
import tomllib
import unittest
from collections import Counter
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from longrca_bench.adapter import TEMPLATE, LongRCABenchAdapter, parity_ids
from longrca_bench.main import main

score = runpy.run_path(str(TEMPLATE / "tests/score.py"))["score"]


class ScoringTests(unittest.TestCase):
    gold: ClassVar[dict] = {
        "question_ID": "test__1",
        "predicted_step": 6,
        "predicted_role": "planner",
        "length": 12,
    }

    def test_role_normalization(self):
        for predicted, expected, credit in [
            ("  DiagnostAgent (-> ActionAgent) ", "DIAGNOSTAGENT", 1),
            ("diagnostagent", "DiagnostAgent (→ JudgeAgent)", 1),
            ("ＰＬＡＮＮＥＲ  (Review)", "planner\t(review)", 1),
            ("Straße", "STRASSE", 1),
            ("Planner (Review)", "planner", 0),
            ("Planner (→ Judge) backup", "planner", 0),
            (" (-> Judge)", " ", 0),
            ("", "", 0),
            (True, "true", 0),
            (3, "3", 0),
            (None, "none", 0),
            (["planner"], "planner", 0),
        ]:
            with self.subTest(predicted=predicted, expected=expected):
                self.assertEqual(
                    score(
                        dict(self.gold, predicted_role=predicted),
                        dict(self.gold, predicted_role=expected),
                    ),
                    {"agent_acc": credit, "step_acc": 1, "step_within_5": 1},
                )

    def test_independent_role_and_step(self):
        self.assertEqual(
            score(dict(self.gold, predicted_role="other"), self.gold),
            {"agent_acc": 0, "step_acc": 1, "step_within_5": 1},
        )
        for step, near in [
            (0, 0),
            (1, 1),
            (11, 1),
            (12, 0),
            (True, 0),
            (6.0, 0),
            ("6", 0),
        ]:
            with self.subTest(step=step):
                self.assertEqual(
                    score(dict(self.gold, predicted_step=step), self.gold),
                    {"agent_acc": 1, "step_acc": 0, "step_within_5": near},
                )

    def test_invalid_or_mismatched_prediction(self):
        for pred in [None, [], {}, dict(self.gold, question_ID="test__2")]:
            self.assertFalse(any(score(pred, self.gold).values()))
        self.assertEqual(
            score(
                dict(self.gold, predicted_step=-1), dict(self.gold, predicted_step=0)
            )["step_within_5"],
            0,
        )


class GenerationTests(unittest.TestCase):
    def test_cli_output_directories(self):
        for args, expected in [
            ([], "datasets/longrca-bench"),
            (["--split", "mini"], "datasets/longrca-bench-mini"),
            (["--split", "parity"], "datasets/longrca-bench-parity"),
            (["--split", "parity", "--output-dir", "custom"], "custom"),
        ]:
            with (
                self.subTest(args=args),
                patch.object(sys, "argv", ["longrca-bench", *args]),
                patch("longrca_bench.main.LongRCABenchAdapter") as adapter,
            ):
                main()
                self.assertEqual(adapter.call_args.kwargs["output_dir"], Path(expected))
                adapter.return_value.run.assert_called_once_with()

    def test_setup_and_execution_network_policies(self):
        config = tomllib.loads((TEMPLATE / "task.toml").read_text())
        self.assertEqual(config["environment"].get("network_mode", "public"), "public")
        self.assertEqual(config["agent"]["network_mode"], "no-network")
        self.assertFalse((TEMPLATE / "environment/docker-compose.yaml").exists())
        self.assertEqual(config["artifacts"], ["/workspace/prediction.json"])
        verifier = config["verifier"]
        self.assertEqual(verifier["environment_mode"], "separate")
        self.assertEqual(verifier["environment"]["network_mode"], "no-network")

    def test_sampling_is_order_independent(self):
        ids = [f"{src}__{i}" for src in "abcde" for i in range(20)]
        subset = parity_ids(ids)
        self.assertEqual(subset, parity_ids(reversed(ids)))
        self.assertEqual(
            Counter(key.split("__")[0] for key in subset), {src: 12 for src in "abcde"}
        )

    def test_subsets_do_not_reuse_or_clean_a_larger_dataset(self):
        rows = [
            {
                "question_ID": f"src__{i}",
                "history": [{"step": 0, "name": "worker", "content": "message"}],
                "mistake_step": 0,
                "mistake_agent": "worker",
            }
            for i in range(14)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, mini = root / "full.parquet", root / "mini.parquet"
            pq.write_table(pa.Table.from_pylist(rows), source)
            pq.write_table(pa.Table.from_pylist(rows[:2]), mini)
            full = root / "full"
            LongRCABenchAdapter(full)._generate(source)
            marker = full / "src-0" / "keep"
            marker.touch()
            for path, selection in [
                (source, {"split": "parity"}),
                (mini, {"split": "mini"}),
                (source, {"limit": 1}),
                (source, {"task_ids": ["src__0"]}),
            ]:
                with (
                    self.subTest(selection=selection),
                    self.assertRaisesRegex(ValueError, "separate --output-dir"),
                ):
                    LongRCABenchAdapter(full, overwrite=True, **selection)._generate(
                        path
                    )
                self.assertTrue(marker.exists())
                self.assertEqual(len(list(full.glob("*/task.toml"))), len(rows))
            for path, split, size in [(source, "parity", 12), (mini, "mini", 2)]:
                dest = root / split
                LongRCABenchAdapter(dest, split=split)._generate(path)
                LongRCABenchAdapter(dest, split=split, overwrite=True)._generate(path)
                self.assertEqual(len(list(dest.glob("*/task.toml"))), size)

    def test_only_history_goes_into_the_image(self):
        history = [{"step": 0, "name": "worker", "content": "开始"}]
        row = {
            "question_ID": "test__1",
            "history": history,
            "mistake_step": 0,
            "mistake_agent": "planner",
            "reason": "private",
        }
        with tempfile.TemporaryDirectory() as tmp:
            adapter = LongRCABenchAdapter(Path(tmp))
            adapter._write(row)
            task = Path(tmp) / "test-1"
            self.assertEqual(
                json.loads((task / "environment/history.jsonl").read_text()), history[0]
            )
            for path in (task / "environment").rglob("*"):
                if path.is_file():
                    self.assertNotIn("planner", path.read_text())
                    self.assertNotIn("private", path.read_text())
            gold = json.loads((task / "tests/gold.json").read_text())
            self.assertEqual(gold["predicted_role"], "planner")
            self.assertEqual(
                score(json.loads((task / "solution/reference.json").read_text()), gold),
                {"agent_acc": 1, "step_acc": 1, "step_within_5": 1},
            )
            with self.assertRaises(FileExistsError):
                adapter._write(row)
