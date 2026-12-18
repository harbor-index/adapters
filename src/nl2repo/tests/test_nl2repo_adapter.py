"""Generation rules that keep the reference repo out of the agent image.

Run with the adapter's Python 3.11 venv so certifi imports:
  src/nl2repo/.venv/bin/python -m unittest scripts.tests.test_nl2repo_adapter
"""

import tempfile
import unittest
from pathlib import Path

from nl2repo.adapter import (
    UPSTREAM_INSTRUCTION,
    ignore_payload,
    package_names,
    reference_install_leaks,
    reference_package_in_workspace,
    site_packages_cleanup,
    uninstall_names,
)


class ReferenceInstallTests(unittest.TestCase):
    def test_non_editable_project_install_leaks(self):
        history = [
            "COPY ./ /project/ # buildkit",
            "RUN /bin/sh -c pip install /project # buildkit",
        ]
        self.assertTrue(reference_install_leaks(history, ["project"]))

    def test_editable_install_does_not_leak(self):
        history = [
            "COPY ./aiofiles-main /project/ # buildkit",
            "RUN /bin/sh -c pip install --no-cache-dir -e .[dev] # buildkit",
        ]
        self.assertFalse(reference_install_leaks(history, ["project"]))

    def test_later_uninstall_clears_the_leak(self):
        history = [
            "RUN /bin/sh -c pip install /project # buildkit",
            "RUN /bin/sh -c pip uninstall -y wsgidav # buildkit",
        ]
        self.assertFalse(reference_install_leaks(history, ["project"]))

    def test_requirements_install_is_not_the_reference(self):
        history = ["RUN /bin/sh -c pip install -r requirements.txt # buildkit"]
        self.assertFalse(reference_install_leaks(history, ["project"]))

    def test_cleanup_removes_the_package_and_dist_info(self):
        script = site_packages_cleanup(["frontmatter", "python_frontmatter"])
        self.assertIn("pip uninstall -y frontmatter python_frontmatter", script)
        self.assertIn("site-packages/frontmatter", script)
        self.assertIn("dist-info", script)

    def test_uninstall_names_come_from_the_reference_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            gold = Path(tmp)
            (gold / "pyproject.toml").write_text('[project]\nname = "python-frontmatter"\n')
            (gold / "frontmatter").mkdir()
            (gold / "frontmatter" / "__init__.py").write_text("")
            names = uninstall_names(gold, {"frontmatter", "pytest"})
            self.assertIn("frontmatter", names)
            self.assertIn("python-frontmatter", names)
            self.assertNotIn("pytest", names)

    def test_package_names_reads_setup_py(self):
        with tempfile.TemporaryDirectory() as tmp:
            gold = Path(tmp)
            (gold / "setup.py").write_text("setup(name='pathlib2')\n")
            self.assertIn("pathlib2", package_names(gold))

    def test_payload_skips_git_venv_and_large_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / "venv").mkdir()
            (root / "keep.py").write_text("x")
            big = root / "emoji.tar"
            big.write_bytes(b"\0" * 32)
            import nl2repo.adapter as adapter

            original = adapter._MAX_ARCHIVE_BYTES
            adapter._MAX_ARCHIVE_BYTES = 8
            try:
                skipped = ignore_payload(str(root), [".git", "venv", "keep.py", "emoji.tar"])
            finally:
                adapter._MAX_ARCHIVE_BYTES = original
            self.assertEqual(skipped, {".git", "venv", "emoji.tar"})

    def test_workspace_reference_package_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gold = root / "gold"
            hidden = root / "hidden"
            (gold / "databases").mkdir(parents=True)
            (gold / "databases" / "__init__.py").write_text("")
            (hidden / "databases").mkdir(parents=True)
            (hidden / "databases" / "__init__.py").write_text("")
            (hidden / "tests").mkdir()
            self.assertEqual(
                reference_package_in_workspace(hidden, gold),
                ["databases"],
            )

    def test_reward_is_zero_before_grade(self):
        script = (
            Path(__file__).resolve().parents[1]
            / "src/nl2repo/task-template/tests/test.sh"
        ).read_text(encoding="utf-8")
        zero = script.index("echo 0 > /logs/verifier/reward.txt")
        grade = script.index("python3 /tests/grade.py")
        self.assertLess(zero, grade)

    def test_instruction_template_is_the_upstream_sentence(self):
        template = (
            Path(__file__).resolve().parents[1]
            / "src/nl2repo/task-template/instruction.md"
        )
        self.assertEqual(template.read_text(encoding="utf-8"), UPSTREAM_INSTRUCTION)


if __name__ == "__main__":
    unittest.main()
