"""Offline verifier checks using only a temporary repository and tiny fake reports."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from swe_need.runtime import grade


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.spec = dict(command="suite", expected_tests=["a", "b"])

    def test_complete_and_missing(self):
        run = Mock(return_value=({"a": "passed", "b": "passed", "c": "passed"}, None))
        result = grade.score(self.spec, run)
        self.assertEqual((result["reward"], result["passed"], result["extra"]), (1, 2, 1))
        run.return_value = ({"a": "passed", "c": "passed"}, None)
        result = grade.score(self.spec, run)
        self.assertEqual((result["reward"], result["missing"], result["extra"]), (0, 1, 1))

    def test_skipped_or_unexpected_failure_cannot_pass(self):
        for key in ("b", "extra"):
            tests = {"a": "passed", "b": "passed", key: "skipped"}
            run = Mock(return_value=(tests, None))
            result = grade.score(self.spec, run)
            self.assertEqual(result["reward"], 0)
            self.assertFalse(result["infra_error"])
            self.assertEqual(run.call_count, 2)

    def test_per_test_retry(self):
        run = Mock(
            side_effect=[({"a": "passed", "b": "failed"}, None), ({"a": "failed", "b": "passed"}, None)]
        )
        result = grade.score(self.spec, run)
        self.assertEqual((result["reward"], result["flaky"]), (1, 1))

    def test_broken_retry_retains_first_counts_and_flags_infrastructure(self):
        first = {"a": "passed", "b": "failed"}
        for fault in ("timeout", "invalid_report", "report_error", "runner_error", None):
            with self.subTest(fault=fault):
                retry = {"b": "passed"} if fault else {}
                run = Mock(side_effect=[(first.copy(), None), (retry, fault)])
                result = grade.score(self.spec, run)
                self.assertEqual(result["reason"], fault or "no_tests_ran")
                self.assertTrue(result["infra_error"])
                self.assertEqual(result["counts"], {"passed": 1, "failed": 1})
                self.assertEqual((result["reward"], result["flaky"]), (0, 0))

    def test_no_implicit_rerun_for_missing_ids(self):
        run = Mock(return_value=({"a": "passed"}, None))
        self.assertEqual(grade.score(self.spec, run)["reason"], "missing_expected")
        run.assert_called_once()

    def test_broken_run_cannot_earn_reward(self):
        for fault in ("timeout", "report_error", "invalid_report", "runner_error"):
            run = Mock(return_value=({"a": "passed", "b": "passed"}, fault))
            result = grade.score(self.spec, run)
            self.assertTrue(result["infra_error"])
            self.assertEqual(result["reward"], 0)

    def test_split_fallback(self):
        self.spec["split_commands"] = ["first", "second"]
        run = Mock(side_effect=[({}, "timeout"), ({"a": "passed"}, None), ({"b": "passed"}, None)])
        self.assertEqual(grade.score(self.spec, run)["reward"], 1)
        run = Mock(side_effect=[({}, "timeout"), ({"a": "passed", "b": "passed"}, None), ({}, "timeout")])
        self.assertEqual(grade.score(self.spec, run)["reward"], 0)

    def test_no_empty_or_repeated_key(self):
        for ids in ([], ["a", "a"]):
            self.spec["expected_tests"] = ids
            with self.assertRaises(ValueError):
                grade.score(self.spec, Mock())


class VerifierTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "src"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.assets = base / "tests"
        (self.assets / "overlay/check").mkdir(parents=True)
        (self.assets / "overlay/check/hidden").write_text("official")
        (self.root / "source").write_text("old\n")
        self.patch = base / "agent.patch"
        self.patch.write_text(
            "diff --git a/source b/source\n--- a/source\n+++ b/source\n@@ -1 +1 @@\n-old\n+new\n"
        )
        self.output = base / "out"
        command = (
            'test "$(cat source)" = new && test "$(cat check/hidden)" = official && '
            """printf '%s' '{"a":"passed"}' > ../out/report.json"""
        )
        self.spec = dict(
            lang="py",
            files=["check/hidden"],
            parser="stub",
            command=command,
            expected_tests=["a"],
            workdir="/src",
        )
        self.native = SimpleNamespace(filter_patch=Mock(side_effect=lambda _, text: (text, [])))

    def evaluate(self):
        def parser(output):
            return json.loads((Path(output) / "report.json").read_text()), None

        return grade.evaluate(
            self.spec,
            self.native,
            {"stub": parser},
            [],
            root=self.root,
            assets=self.assets,
            patch_file=self.patch,
            output=self.output,
        )

    def test_replay_and_protected_overlay(self):
        (self.root / "check").mkdir()
        (self.root / "check/hidden").write_text("untrusted")
        self.assertEqual(self.evaluate()["reward"], 1)
        self.native.filter_patch.assert_called_once()
        self.assertEqual((self.root / "source").read_text(), "new\n")

    def test_stale_report_cannot_pass_base(self):
        self.patch.write_text("")
        self.output.mkdir()
        (self.output / "report.json").write_text('{"a":"passed"}')
        self.assertEqual(self.evaluate()["reward"], 0)

    def test_invalid_patch(self):
        self.patch.write_text(self.patch.read_text().replace("-old", "-missing"))
        with self.assertRaisesRegex(grade.BadPatch, "patch_apply_failed"):
            self.evaluate()

    def test_preserve_crlf_and_non_utf8_patch_bytes(self):
        (self.root / "source").write_bytes(b"old\r\n")
        self.patch.write_bytes(self.patch.read_bytes().replace(b"-old\n+new\n", b"-old\r\n+new\xff\r\n"))
        self.spec["command"] = """printf '%s' '{"a":"passed"}' > ../out/report.json"""
        self.assertEqual(self.evaluate()["reward"], 1)
        self.assertEqual((self.root / "source").read_bytes(), b"new\xff\r\n")

    def test_symlink_under_overlay_path(self):
        (self.root / "check").symlink_to(self.assets)
        with self.assertRaisesRegex(grade.BadPatch, "overlay_parent_changed"):
            self.evaluate()
        self.assertFalse((self.assets / "hidden").exists())

    def test_reject_linked_report(self):
        self.spec["command"] = "ln -s ../agent.patch ../out/report.json"
        self.assertEqual(self.evaluate()["reason"], "invalid_report")

    def test_changed_overlay_blocks_reward(self):
        self.spec["command"] += "; echo modified > check/hidden"
        with self.assertRaisesRegex(grade.BadPatch, "overlay_modified"):
            self.evaluate()

    def test_protect_overlay_paths(self):
        for path in ("../source", "/src/source", "inside/.git/config"):
            with self.assertRaisesRegex(ValueError, "invalid overlay path"):
                grade.read_overlay(self.assets, [path])

    def test_go_nonzero_exit_with_passing_leaves_cannot_pass(self):
        self.spec.update(
            lang="go",
            expected_tests=["pkg.Test/sub"],
            command=(
                """printf '%s' '{"pkg.Test":"failed","pkg.Test/sub":"passed"}' > ../out/report.json; exit 1"""
            ),
        )
        result = self.evaluate()
        self.assertEqual(result["counts"], {"passed": 1})
        self.assertEqual((result["passed"], result["extra"]), (1, 0))
        self.assertEqual(result["reason"], "runner_error")
        self.assertTrue(result["infra_error"])
        self.assertEqual(result["reward"], 0)

    def test_command_timeout(self):
        self.assertIsNone(grade.run_command("sleep 2", self.root, 0.05, None))

    def test_exit_status_and_both_outputs_agree(self):
        for reward, infra, code in ((1, False, 0), (0, False, 1), (0, True, 1)):
            detail = dict(reward=reward, infra_error=infra)
            self.assertEqual(grade.write_verdict(self.assets, detail), code)
            self.assertEqual((self.assets / "reward.txt").read_text().strip(), str(reward))
            self.assertEqual(json.loads((self.assets / "detail.json").read_text()), detail)

    def test_publish_replaces_link_without_writing_target(self):
        target = self.assets / "reward.txt"
        target.symlink_to(self.patch)
        original = self.patch.read_bytes()
        grade.publish(self.assets, target.name, "0")
        self.assertEqual(target.read_text(), "0\n")
        self.assertFalse(target.is_symlink())
        self.assertEqual(self.patch.read_bytes(), original)
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)
