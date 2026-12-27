"""Exercise source scoring with local synthetic Parquet and JSONL files."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from longrca_bench.adapter import SHA256
from longrca_bench.score_source import score_round


class SourceScoringTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parquet = Path(tmp.name) / "full.parquet"
        self.records = Path(tmp.name) / "records.jsonl"
        rows = [
            {
                "question_ID": f"{source}__{i}",
                "history": [{"step": n} for n in range(7)],
                "mistake_agent": "Planner",
                "mistake_step": 0,
            }
            for source in "abcde"
            for i in range(12)
        ]
        pq.write_table(pa.Table.from_pylist(rows), self.parquet)
        digest = hashlib.sha256(self.parquet.read_bytes()).hexdigest()
        self.enterContext(patch.dict(SHA256, full=digest))
        self.rows = [
            {
                "question_ID": row["question_ID"],
                "prediction": {
                    "question_ID": row["question_ID"],
                    "predicted_role": "PLANNER (→ Judge)",
                    "predicted_step": 0,
                },
            }
            for row in rows
        ]

    def evaluate(self, rows):
        self.records.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return score_round(self.parquet, self.records)

    def test_scores_by_id_without_repairing_predictions(self):
        del self.rows[0]["prediction"]["question_ID"]
        self.rows[1]["prediction"]["question_ID"] = self.rows[2]["question_ID"]
        self.rows[2].update(status="context_overflow", prediction={})
        self.rows[3].update(status="unparseable", prediction={})
        self.rows[4]["prediction"]["predicted_step"] = 5
        self.rows[5]["prediction"]["predicted_step"] = 6
        self.assertEqual(
            self.evaluate(reversed(self.rows)),
            {
                "n": 60,
                "metrics": {
                    "agent_acc": 56 / 60,
                    "step_acc": 54 / 60,
                    "step_within_5": 55 / 60,
                },
            },
        )

    def test_rejects_incomplete_or_malformed_rounds(self):
        for rows, message in [
            (self.rows[:-1], "Incomplete"),
            (self.rows[:-1] + [self.rows[0]], "duplicate"),
            ([{"question_ID": "other", "prediction": {}}], "unknown"),
            ([{"question_ID": "a__0"}], "prediction"),
        ]:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                self.evaluate(rows)

    def test_rejects_different_parquet(self):
        self.parquet.write_bytes(b"wrong revision")
        with self.assertRaisesRegex(ValueError, "pinned"):
            self.evaluate(self.rows)
