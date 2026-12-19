from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dcp_bench_open.adapter import copy_task_template, pinned_build_inputs, sha256


class TestBuildInputs(unittest.TestCase):
    def test_grader_bytecode_does_not_change_task_contents(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / "template"
            tests = template / "tests"
            tests.mkdir(parents=True)
            (tests / "grade.py").write_text("pass\n")
            copy_task_template(template, root / "before")

            # Importing the grader in test_grading.py can populate this directory.
            cache = tests / "__pycache__"
            cache.mkdir()
            (cache / "grade.cpython-312.pyc").touch()
            (tests / "grade.pyc").touch()
            (template / "old.pyo").touch()
            copy_task_template(template, root / "after")

            def contents(directory):
                return {p.relative_to(directory): p.read_bytes() if p.is_file() else None
                        for p in directory.rglob("*")}

            self.assertEqual(contents(root / "before"), contents(root / "after"))
            self.assertEqual((root / "after/tests/grade.py").read_text(), "pass\n")

    def test_different_case_contents_select_different_docker_sources(self):
        with TemporaryDirectory() as temp:
            sources = []
            for task in ("alpha", "bravo"):
                context = Path(temp) / task
                context.mkdir()
                case = context / "case.json"
                case.write_text(f'{{"problem": "{task}"}}\n')
                recipe = pinned_build_inputs(context, ("case.json",), "/tests")
                directory = next(context.glob("inputs-*"))
                self.assertEqual((directory / "case.json").read_bytes(), case.read_bytes())
                self.assertIn(f"COPY {directory.name}/ /tests/", recipe)
                self.assertIn(f"{sha256(case)}  /tests/case.json", recipe)
                sources.append(directory.name)
            self.assertNotEqual(*sources)
