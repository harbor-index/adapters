import importlib.util
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

path = Path(__file__).parents[1] / "src/swe_rpg/task-template/tests/grade.py"
spec = importlib.util.spec_from_file_location("grade", path)
grade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grade)


class ResolutionTest(TestCase):
    instance = {"instance_id": "sample", "FAIL_TO_PASS": ["a", "b"], "PASS_TO_PASS": ["c"]}

    def test_missing_names_are_separate_from_failures(self):
        result = grade.status_to_report(self.instance, {"a": "pass", "c": "skip"})
        self.assertTrue(result["resolved"])
        self.assertEqual(result["FAIL_TO_PASS"]["missing"], ["b"])
        self.assertEqual(result["PASS_TO_PASS"]["skipped"], ["c"])

    def test_regression_or_no_fixed_test_fails(self):
        for status in ({"a": "pass", "b": "fail"}, {"a": "pass", "c": "fail"}, {"c": "pass"}, {}):
            with self.subTest(status=status):
                self.assertFalse(grade.status_to_report(self.instance, status)["resolved"])

    def test_parser_failure_is_not_a_test_failure(self):
        with self.assertRaises(ValueError):
            grade.run_parser('def parser(log): return {"a": "unknown"}', "")
        with self.assertRaises(RuntimeError):
            grade.run_parser('def parser(log): raise RuntimeError("parser error")', "")

    def test_renamed_test_is_reset_on_both_paths(self):
        self.assertEqual(grade.test_patch_files("diff --git a/old.py b/new.py"), ["old.py", "new.py"])

    def test_test_paths_allow_files_and_missing_components(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a").touch()
            self.assertFalse(grade.conflicts_with_test(root, "a"))
            self.assertFalse(grade.conflicts_with_test(root, "b/c"))
            self.assertTrue(grade.conflicts_with_test(root, "a/c"))
            (root / "b").mkdir()
            self.assertTrue(grade.conflicts_with_test(root, "b"))
            (root / "link").symlink_to(root / "b")
            self.assertTrue(grade.conflicts_with_test(root, "link/c"))
            self.assertTrue(grade.conflicts_with_test(root, "link"))

    def test_invalid_hidden_paths_are_setup_errors(self):
        for name in ("/tmp/result", "a/../b", "."):
            with self.subTest(path=name), self.assertRaises(ValueError):
                grade.conflicts_with_test(Path.cwd(), name)

    def test_unexpected_stage_setup_error_propagates(self):
        with patch.object(grade.subprocess, "run", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                grade.run_stage(path)

    def test_strict_diagnostic_keeps_the_upstream_reward(self):
        full = {"a": "pass", "b": "pass", "c": "pass"}
        self.assertTrue(grade.strict_resolved(grade.status_to_report(self.instance, full)))
        for name in ("a", "c"):
            for outcome in ("skip", None):
                with self.subTest(name=name, outcome=outcome):
                    statuses = full.copy()
                    if outcome:
                        statuses[name] = outcome
                    else:
                        del statuses[name]
                    report = grade.status_to_report(self.instance, statuses)
                    self.assertTrue(report["resolved"])
                    self.assertFalse(grade.strict_resolved(report))
        self.assertFalse(grade.strict_resolved(grade.status_to_report(self.instance, {})))
