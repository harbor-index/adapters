"""Exercise both halves of the smoke test without a network or model."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from longrca_bench.adapter import SHA256, LongRCABenchAdapter, parity_ids
from longrca_bench.preflight import check_inputs
from longrca_bench.score_source import score_round
from longrca_bench.source import run_round, source_ids


class PreflightTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "full.parquet"
        self.tasks = self.root / "sanity"
        rows = [
            {
                "question_ID": f"{src}__{i}",
                "history": [
                    {"step": 0, "content": f"private log {i} 中文", "name": "worker"}
                ],
                "mistake_step": 0,
                "mistake_agent": "worker",
            }
            for src in "abcde"
            for i in range(16)
        ]
        pq.write_table(pa.Table.from_pylist(rows), self.path)
        self.enterContext(
            patch.dict(SHA256, full=hashlib.sha256(self.path.read_bytes()).hexdigest())
        )
        LongRCABenchAdapter(self.tasks, split="sanity", parquet=self.path).run()

    async def test_same_five_source_and_harbor_inputs_without_leaking_text(self):
        ids = source_ids(self.path, "sanity")
        self.assertEqual({qid.split("__")[0] for qid in ids}, set("abcde"))
        self.assertFalse(ids & source_ids(self.path))
        tokenizer = SimpleNamespace(
            encode=lambda text, add_special_tokens: SimpleNamespace(ids=list(text))
        )
        report = check_inputs(self.path, self.tasks, "sanity", tokenizer)
        self.assertNotIn("private log", json.dumps(report))
        self.assertEqual(report["n"], 5)
        expected = {r["question_ID"]: r for r in report["inputs"]}

        async def fake(model, prompt):
            self.assertEqual(model, "offline")
            qid = next(q for q in ids if f'"{q}"' in prompt)
            self.assertEqual(expected[qid]["content_tokens"], len(prompt))
            self.assertEqual(expected[qid]["utf8_bytes"], len(prompt.encode()))
            self.assertEqual(
                expected[qid]["prompt_sha256"],
                hashlib.sha256(prompt.encode()).hexdigest(),
            )
            return {
                "question_ID": qid,
                "predicted_role": "worker",
                "predicted_step": 0,
            }, {}

        out = self.root / "records.jsonl"
        with patch("longrca_bench.source.predict", side_effect=fake) as request:
            await run_round(self.path, "offline", out, "sanity")
        self.assertEqual(request.await_count, 5)
        scores = score_round(self.path, out, "sanity")
        self.assertEqual(scores["n"], 5)
        self.assertEqual(set(scores["metrics"].values()), {1})
        with self.assertRaisesRegex(ValueError, "unexpected split"):
            score_round(self.path, out)

    def test_sanity_is_the_next_hash_per_source(self):
        ids = [f"{src}__{i}" for src in "abcde" for i in range(16)]
        self.assertEqual(
            parity_ids(reversed(ids), "sanity"), source_ids(self.path, "sanity")
        )
        for src in "abcde":
            ranked = sorted(
                (q for q in ids if q.startswith(src)),
                key=lambda q: hashlib.sha256(q.encode()).digest(),
            )
            self.assertEqual(parity_ids(ranked), set(ranked[:12]))
            self.assertEqual(parity_ids(ranked, "sanity"), {ranked[12]})

    def test_detects_mismatched_history_identity_and_directory(self):
        task = next(self.tasks.iterdir())
        for path, value, reason in [
            (task / "environment/history.jsonl", "truncated", "Prompt mismatch"),
            (task / "task.toml", '[metadata]\nquestion_id = "wrong"', "identity"),
        ]:
            raw = path.read_bytes()
            path.write_text(value)
            with self.assertRaisesRegex(ValueError, reason):
                check_inputs(self.path, self.tasks, "sanity")
            path.write_bytes(raw)
        (self.tasks / "extra").mkdir()
        (self.tasks / "extra/task.toml").touch()
        with self.assertRaisesRegex(ValueError, "extra tasks"):
            check_inputs(self.path, self.tasks, "sanity")
        (task / "task.toml").unlink()
        with self.assertRaisesRegex(ValueError, "Missing task"):
            check_inputs(self.path, self.tasks, "sanity")
