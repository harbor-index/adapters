"""Local generator invariants. No downloads, Docker or inference required."""

import json
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from cmt_benchmark import adapter
from cmt_benchmark.single_turn import request_for


def source_rows():
    return [
        {
            "index": i,
            "prompt": f"Find the \\text{{value}} for problem {i}.",
            "type": "ED",
            "solution": "$\\boxed{" + str(i) + "x'}$",
            "parameters": "$x'$",
            "functions": "",
        }
        for i in range(50)
    ]


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rows = source_rows()

    def generate(self, **options):
        data = b"".join(json.dumps(row).encode() + b"\n" for row in self.rows)
        files = {"cmt.jsonl": data, "evaluate.py": b"# grading module"}
        with patch.object(adapter, "load_sources", return_value=files):
            return adapter.CMTBenchmarkAdapter(self.root, **options).run()

    def test_nonzero_ids_retain_source_fields(self):
        self.assertEqual(
            self.generate(task_ids=["cmt-benchmark/cmt-046", "1", "cmt-016"], limit=2),
            2,
        )
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), ["cmt-001", "cmt-046"]
        )
        for idx in (1, 46):
            task = self.root / f"cmt-{idx:03d}"
            row = self.rows[idx].copy()
            prompt = row.pop("prompt")
            self.assertEqual(
                json.loads((task / f"tests/reference-{task.name}.json").read_bytes()),
                row,
            )
            spec = tomllib.loads((task / "task.toml").read_text())
            self.assertEqual(spec["task"]["name"], "cmt-benchmark/" + task.name)
            self.assertEqual(spec["verifier"]["environment_mode"], "separate")
            self.assertEqual(
                spec["verifier"]["environment"]["network_mode"], "no-network"
            )
            self.assertEqual(
                [p.name for p in (task / "environment").iterdir()], ["Dockerfile"]
            )
            instruction = (task / "instruction.md").read_text()
            self.assertNotIn(row["solution"], instruction)
            self.assertEqual(
                request_for(instruction, "test")["messages"][1]["content"], prompt
            )
            # Use a private directory to check literal shell quoting of apostrophes, braces and dollars.
            solution = (
                (task / "solution/solve.sh")
                .read_text()
                .replace("/logs/artifacts", "artifacts")
            )
            subprocess.run(
                ["sh", "-eu"], input=solution, text=True, cwd=task, check=True
            )
            self.assertEqual(
                (task / "artifacts/answer.txt").read_text(), row["solution"]
            )

    def test_equal_size_references_have_distinct_build_paths(self):
        self.generate(task_ids=["13", "15"])
        paths = []
        for idx in (13, 15):
            tests = self.root / f"cmt-{idx:03d}" / "tests"
            (reference,) = tests.glob("reference-cmt-*.json")
            self.assertEqual(json.loads(reference.read_bytes())["index"], idx)
            self.assertIn(
                "COPY --chmod=0444 reference-cmt-*.json /tests/",
                (tests / "Dockerfile").read_text(),
            )
            paths.append(reference)
        self.assertEqual(paths[0].stat().st_size, paths[1].stat().st_size)
        self.assertNotEqual(paths[0].name, paths[1].name)

    def test_duplicate_ids_unknown_and_limit(self):
        for params in (
            {"task_ids": ["2", "cmt-002"]},
            {"task_ids": ["50"]},
            {"limit": 0},
            {"split": "sanity", "task_ids": ["0"]},
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.generate(**params)
        self.rows[1]["index"] = 0
        with self.assertRaises(ValueError):
            self.generate()
        self.assertFalse(list(self.root.iterdir()))

    def test_reproducible_safe_overwrite(self):
        self.generate(limit=2)
        original = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaises(ValueError):
            self.generate(limit=2)
        self.generate(limit=2, overwrite=True)
        self.assertEqual(
            original, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        )
        first = self.root / "cmt-000/instruction.md"
        first.write_text("keep this")
        added = self.root / "cmt-001/additional-file"
        added.write_text("user data")
        with self.assertRaises(ValueError):
            self.generate(limit=2, overwrite=True)
        self.assertEqual(first.read_text(), "keep this")
        self.assertEqual(added.read_text(), "user data")
        (self.root / "cmt-002").symlink_to(
            self.root / "cmt-000", target_is_directory=True
        )
        with self.assertRaises(ValueError):
            self.generate(task_ids=["2"], overwrite=True)

    def test_source_integrity(self):
        (self.root / "cmt.jsonl").write_bytes(b"unexpected release")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch for cmt.jsonl"):
            adapter.load_sources(self.root)
