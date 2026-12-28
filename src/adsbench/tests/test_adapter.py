"""Conversion and verifier checks against the pinned release, without an agent."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from adsbench.main import main

from adsbench import adapter


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Fetch once, or use a local checkout for fully offline tests.
        cls.source = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        checkout = os.environ.get("ADSBENCH_SOURCE_DIR")
        for name in adapter.SHA256:
            path = cls.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(
                adapter.read_source(name, Path(checkout) if checkout else None)
            )

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "dataset"

    def generate(self, **kwargs):
        return adapter.AdsBenchAdapter(
            self.output, source_dir=self.source, **kwargs
        ).run()

    def test_frozen_split(self):
        self.assertEqual(self.generate(), (25, 0))
        tasks = json.loads((self.source / adapter.TASKS).read_bytes())["tasks"]
        answers = json.loads(
            (self.source / adapter.GOLD).read_bytes(), parse_float=Decimal
        )["answers"]
        prompts = hashlib.sha256()
        for task in tasks:
            name = f"adsbench-{task['id'].lower()}"
            directory = self.output / name
            config = tomllib.loads((directory / "task.toml").read_text())
            self.assertEqual(config["task"]["name"], f"parallel-ai/{name}")
            self.assertEqual(config["environment"]["network_mode"], "public")
            self.assertEqual(config["agent"]["network_mode"], "no-network")
            self.assertEqual(config["verifier"]["network_mode"], "no-network")
            self.assertEqual(
                config["verifier"]["environment"]["network_mode"], "no-network"
            )
            for key in ("build_timeout_sec", "cpus", "memory_mb", "storage_mb", "gpus"):
                self.assertEqual(
                    config["verifier"]["environment"][key], config["environment"][key]
                )
            self.assertEqual(config["agent"]["user"], "solver")
            self.assertEqual(config["agent"]["timeout_sec"], 600)
            self.assertEqual(config["artifacts"], ["/workspace/answer.json"])
            self.assertEqual(config["verifier"]["environment_mode"], "separate")
            text = (directory / "instruction.md").read_text()
            prompt, _, suffix = text.rpartition("\n\n")
            self.assertIn("/workspace/answer.json", suffix)
            self.assertNotIn("harbor", suffix.lower())
            prompts.update(prompt.encode())

            env = directory / "environment"
            self.assertEqual({p.name for p in env.iterdir()}, {"Dockerfile", "inputs"})
            self.assertEqual(
                {p.name for p in (env / "inputs").iterdir()}, set(task["files"])
            )
            for key, content in task["files"].items():
                self.assertEqual((env / "inputs" / key).read_bytes(), content.encode())
            self.assertEqual(
                (directory / "tests/grader.py").read_bytes(),
                (self.source / adapter.GRADER).read_bytes(),
            )

            # Compare the serialized values to the original decimals, including trap signatures.
            gold = answers[task["id"]]
            case = json.loads(
                (directory / "tests/case.json").read_bytes(), parse_float=Decimal
            )
            self.assertEqual(
                case["task"], {key: task[key] for key in ("id", "track", "category")}
            )
            self.assertEqual(
                case["gold"],
                {
                    key: gold[key]
                    for key in (
                        "category",
                        "expected",
                        "output_schema",
                        "trap_signatures",
                    )
                },
            )
            oracle = json.loads(
                (directory / "solution/answer.json").read_bytes(), parse_float=Decimal
            )
            self.assertEqual(oracle, gold["expected"])

        # Concatenated build_prompt_for_mode("workspace_files", task) from upstream taskset.py.
        self.assertEqual(
            prompts.hexdigest(),
            "ca7f45bf6f0f383491de297bc99422511df29dda7529f66ffcf31bf404f5c119",
        )

    def test_decimal_precision(self):
        # Exercise a value binary floats cannot round-trip, without altering the release.
        source = self.root / "source"
        for filename in adapter.SHA256:
            path = source / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((self.source / filename).read_bytes())
        gold = source / adapter.GOLD
        data = json.loads(gold.read_bytes())
        expected = data["answers"]["T01"]["expected"]
        key = next(iter(expected))
        expected[key] = "replace_me"
        number = "0.12345678901234567890123456789"
        gold.write_text(json.dumps(data).replace('"replace_me"', number))
        with patch.dict(
            adapter.SHA256,
            {adapter.GOLD: hashlib.sha256(gold.read_bytes()).hexdigest()},
        ):
            adapter.AdsBenchAdapter(self.output, source_dir=source, limit=1).run()
        task = self.output / "adsbench-t01"
        for path in ("tests/case.json", "solution/answer.json"):
            content = json.loads((task / path).read_bytes(), parse_float=Decimal)
            values = content["gold"]["expected"] if "gold" in content else content
            self.assertEqual(values[key], Decimal(number))

    def test_selection_and_overwrite(self):
        self.assertEqual(
            self.generate(task_ids=["adsbench-t25", "adsbench-t07"], limit=1), (1, 0)
        )
        self.assertEqual([p.name for p in self.output.iterdir()], ["adsbench-t07"])
        existing = self.output / "adsbench-t07/instruction.md"
        original = existing.read_bytes()
        existing.write_text("edited")
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            self.generate(task_ids=["adsbench-t07", "adsbench-t01"])
        self.assertEqual(existing.read_text(), "edited")
        self.assertFalse((self.output / "adsbench-t01").exists())
        self.generate(limit=1)
        unrelated = self.output / "adsbench-t01/instruction.md"
        unrelated.write_text("unchanged")
        self.assertEqual(
            self.generate(task_ids=["adsbench-t07"], overwrite=True), (1, 0)
        )
        self.assertEqual(existing.read_bytes(), original)
        self.assertEqual(unrelated.read_text(), "unchanged")

    def test_selection_is_transactional(self):
        self.generate(limit=2)
        first, second, third = [
            self.output / n for n in ["adsbench-t01", "adsbench-t02", "adsbench-t03"]
        ]
        # A failed installation or a stale second target must leave the first untouched.
        original = second / "instruction.md"
        original.write_bytes(b"x" * original.stat().st_size)
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            self.generate(limit=3)
        self.assertFalse(third.exists())
        self.assertEqual(original.read_bytes()[:1], b"x")
        (first / "instruction.md").write_text("keep this edit")
        rename = Path.rename

        def fail_install(path, target):
            if target == second and not path.parent.name.startswith(".previous-"):
                raise OSError("injected install failure")
            return rename(path, target)

        with (
            patch.object(Path, "rename", fail_install),
            self.assertRaisesRegex(OSError, "install failure"),
        ):
            self.generate(limit=3, overwrite=True)
        self.assertEqual((first / "instruction.md").read_text(), "keep this edit")
        self.assertEqual(original.read_bytes()[:1], b"x")
        self.assertEqual(set(self.output.iterdir()), {first, second})

    def test_overwrite_rejects_malformed_task_table(self):
        target = self.output / "adsbench-t01"
        target.mkdir(parents=True)
        config = target / "task.toml"
        for value in ('task = "not a table"', "task = []", "title = 1"):
            with self.subTest(value=value):
                config.write_text(value)
                with self.assertRaisesRegex(ValueError, "different task"):
                    self.generate(limit=1, overwrite=True)
                self.assertEqual(config.read_text(), value)

    def test_incomplete_or_unrelated_directories(self):
        target = self.output / "adsbench-t01"
        target.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        with self.assertRaisesRegex(ValueError, "non-task"):
            self.generate(limit=1, overwrite=True)
        (target / "task.toml").write_text('[task]\nname = "other/project"\n')
        with self.assertRaisesRegex(ValueError, "different task"):
            self.generate(limit=1, overwrite=True)
        target.rename(self.output / "other")
        with self.assertRaisesRegex(ValueError, "Unexpected task"):
            self.generate(overwrite=True)
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.generate(task_ids=[target.name, target.name])

    def test_reuse_requires_identical_files_and_modes(self):
        self.generate(limit=1)
        self.assertEqual(self.generate(limit=1), (0, 1))
        task = self.output / "adsbench-t01"
        script = task / "tests/test.sh"
        script.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        script.chmod(0o755)
        extra = task / "environment/unexpected.txt"
        extra.write_text("stale input")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        self.assertEqual(self.generate(limit=1, overwrite=True), (1, 0))
        self.assertFalse(extra.exists())
        # A link to identical bytes is still a different task.
        saved = script.rename(self.root / "saved")
        script.symlink_to(saved)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)

    def test_cli_default_output(self):
        args = ["adsbench", "--source-dir", str(self.source), "--limit", "1"]
        with chdir(self.root), patch.object(sys, "argv", args):
            main()
        task = self.root / "datasets/adsbench/adsbench-t01"
        self.assertTrue((task / "task.toml").is_file())

    def test_invalid_selection(self):
        with self.assertRaisesRegex(ValueError, "Unknown task IDs"):
            self.generate(task_ids=["adsbench-t01", "adsbench-b01"])
        with self.assertRaisesRegex(ValueError, "positive"):
            self.generate(limit=0)
        self.assertFalse(self.output.exists())

    def test_corrupt_source(self):
        for name in adapter.SHA256:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                adapter.read_source(name, self.root)

    def test_strict_verifier(self):
        self.generate(limit=1)
        directory = self.output / "adsbench-t01"
        response = self.root / "answer.json"
        reward = self.root / "verifier/reward.txt"
        script = (directory / "tests/test.sh").read_text()
        script = script.replace("/usr/local/bin/python3", '"' + sys.executable + '"')
        script = script.replace(
            "/tests/verify.py", '"' + str(directory / "tests/verify.py") + '"'
        )
        script = script.replace("/workspace/answer.json", "answer.json")
        script = script.replace("/logs/verifier", "verifier")
        answer = (directory / "solution/answer.json").read_bytes()

        breakdown = reward.with_name("breakdown.json")

        def check(expected):
            reward.unlink(missing_ok=True)
            result = subprocess.run(
                ["bash", "-c", script],
                cwd=self.root,
                check=False,
                capture_output=True,
                timeout=5,
            )
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.returncode, expected)
            self.assertEqual(reward.read_text(), f"{1 - expected}\n")

            self.assertFalse(reward.with_suffix(".json").exists())
            scores = json.loads(breakdown.read_text())
            self.assertEqual(scores["reward"], 1 - expected)
            return scores

        missing = check(1)
        self.assertEqual(missing["fields_passed"], 0)
        response.write_bytes(answer)
        gold = check(0)
        self.assertGreater(gold["fields_total"], 0)
        self.assertEqual(gold["fields_total"], missing["fields_total"])
        self.assertEqual(gold["fields_passed"], gold["fields_total"])
        self.assertEqual(gold["strict_json_clean"], 1)
        self.assertEqual(gold["passed_recoverable"], 1)
        response.write_bytes(b"Answer: " + answer)
        self.assertEqual(check(1), {**gold, "reward": 0, "strict_json_clean": 0})
        obj = json.loads(answer)
        key = next(iter(obj))
        for invalid in (
            b"",
            b"\xff",
            b"{}",
            b'{"a":' + b"[" * 1000 + b"1" + b"]" * 1000 + b"}",
            b"```json\n" + answer + b"```",
            json.dumps({**obj, "extra": 1}).encode(),
            json.dumps({**obj, key: str(obj[key])}).encode(),
            json.dumps({**obj, key: obj[key] + 0.001}).encode(),
            b'{"' + key.encode() + b'":0,' + answer[1:],
            answer + b" " * 65536,
        ):
            with self.subTest(raw=invalid[:50]):
                response.write_bytes(invalid)
                check(1)
        response.unlink()
        response.symlink_to(directory / "solution/answer.json")
        check(1)
        response.unlink()
        os.mkfifo(response)
        check(1)

        response.unlink()
        response.write_bytes(answer)
        reward.write_text("1")
        json_reward = reward.with_suffix(".json")
        json_reward.write_text('{"reward": 1}')
        (directory / "tests/grader.py").write_text(
            "def grade_attempt(*args): raise ValueError('broken grader')"
        )
        result = subprocess.run(
            ["bash", "-c", script], cwd=self.root, capture_output=True, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"broken grader", result.stderr)
        self.assertFalse(reward.exists())
        self.assertFalse(json_reward.exists())
        self.assertFalse(breakdown.exists())
