import importlib.util
from pathlib import Path
from unittest import TestCase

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
