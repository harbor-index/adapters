"""Check per-image setup without executing privileged build commands."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from swe_need import adapter
from swe_need.adapter import TEMPLATE, render, verifier_setup
from swe_need.evaluator import Evaluator, rust_command


class SetupTests(unittest.TestCase):
    def test_hidden_inputs_stay_out_of_the_build(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("env/docker/run.sh", "env/adapters.py", "LICENSE", "base.tar.gz"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

        class FixtureEvaluator(Evaluator):
            def __init__(self, source):
                self.preamble = "Context. "
                self.native = ""
                self.pg = Mock()
                self.pg.bench_files.return_value = ["test.py"]
                self.pg._test_cmd.return_value = ("pytest test.py", "pytest_junit")

        tag = "flask5812w"
        row = dict(
            instance_id=tag,
            language="python",
            repo="example/project",
            base_commit="0" * 40,
            problem_statement="Issue {{text}}",
            reference_patch="private answer",
            hidden_tests='{"test.py":"private check"}',
            expected_tests=["test_case"],
        )
        with (
            patch.object(adapter.release, "rows", return_value={tag: row}),
            patch.object(adapter.release, "upstream", return_value=root),
            patch.object(adapter, "prepare_base", return_value=root / "base.tar.gz"),
            patch.object(adapter, "Evaluator", FixtureEvaluator),
        ):
            task = adapter.SweNeedAdapter(root, task_ids=[tag], output_dir=root / "out")._generate(tag)

        self.assertEqual((task / "instruction.md").read_text(), "Context. Issue {{text}}")
        self.assertEqual((task / "solution/reference.patch").read_text(), "private answer")
        self.assertEqual((task / "tests/overlay/test.py").read_text(), "private check")
        spec = json.loads((task / "tests/spec.json").read_text())
        self.assertEqual(spec["protected"], ["test.py"])
        self.assertEqual(spec["expected_tests"], ["test_case"])
        for path in (task / "environment").rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private answer", path.read_bytes())
                self.assertNotIn(b"private check", path.read_bytes())

    def script(self, lang, repo):
        setup = verifier_setup(dict(language=lang, repo=repo))
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "test.sh"
            launcher.write_bytes((TEMPLATE / "tests/test.sh").read_bytes())
            render(launcher, setup=setup)
            subprocess.run(["bash", "-n", launcher], check=True)
            text = launcher.read_text()
        self.assertNotIn("{{", text)
        if setup:
            self.assertLess(text.index("reward.txt"), text.index(setup))
            self.assertLess(text.index(setup), text.index("/tests/grade.py"))
        return setup

    def test_rhai_grants_one_generated_file(self):
        self.assertEqual(
            self.script("rust", "rhaiscript/rhai"), "chown -h 65534:65534 /src/src/config/hashing_env.rs\n"
        )
        self.assertEqual(self.script("rust", "sharkdp/hyperfine"), "")

    def test_rust_feature_gates_for_full_command_and_splits(self):
        selector = "cargo nextest run --test "
        for cmd in (selector + "first", selector + "first; " + selector + "second"):
            result = rust_command("rhai1142w", cmd)
            switch = " --features grain,debugging"
            self.assertEqual(result.count(switch), cmd.count(selector))
            for tag in ("rhai1132w", "rhai1173w", "rhai1229w"):
                self.assertEqual(result.replace(switch, ""), rust_command(tag, cmd))
        with self.assertRaises(ValueError):
            rust_command("rhai1142w", "cargo test")

    def test_vitest_workspace_binary_only(self):
        self.assertEqual(
            self.script("typescript", "vitest-dev/vitest"),
            "chown -h 65534:65534 /src/packages/vitest/vitest.mjs\n",
        )
        self.assertEqual(self.script("typescript", "other/repo"), "")

    def test_go_only_seeds_build_cache(self):
        setup = self.script("go", "go-git/go-git")
        self.assertIn("cp -R /root/.cache/go-build /tmp/.cache/", setup)
        self.assertNotIn("/out", setup)
        self.assertEqual(self.script("python", "pallets/flask"), "")
