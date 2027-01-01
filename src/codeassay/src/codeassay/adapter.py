"""Generate Harbor tasks from CodeAssay (extended version, 386 Python tasks).

Each CodeAssay task (``tasks/python/<id>/`` of https://github.com/Code-Assay/CodeAssay) holds
``task.yaml`` (title and description), the reference solution ``src/solution.py``, the public tests
``tests_public/test_solution.py`` (shown to the model) and the hidden tests
``tests_hidden/test_solution.py`` (used for grading). A program is correct when every hidden test
passes.

The generated task mirrors the workspace of the CodeAssay driver (``prepare_task`` in
``scripts/ext/r3_run.py``): the agent works in ``/app``, which holds only ``task.yaml``, the public
tests and a stub ``src/solution.py``. Grading runs in a second container that receives this program and
the hidden tests, so the hidden tests are never in the container of the agent. The reference solution
is in ``solution/``, which only the oracle agent gets.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

CODEASSAY_REPO_URL = "https://github.com/Code-Assay/CodeAssay.git"
# Release 3.2.0 of CodeAssay (tag ``extension-2026``), the state of the 386-task extended version.
CODEASSAY_REF = "extension-2026"
CODEASSAY_COMMIT = "9daf254942962995886a4dff1979045b0e070724"

TASK_NAME_PREFIX = "code-assay/codeassay__"
TEMPLATE_DIR = Path(__file__).parent / "task-template"

# The stub that the CodeAssay driver writes into the workspace before the model is called
# (``prepare_task`` in ``scripts/ext/r3_run.py``).
STUB_SOLUTION = "def solve(*args, **kwargs):\n    return None\n"

CATEGORY_NAMES = {
    "ADS": "algorithms-and-data-structures",
    "SPT": "string-and-text-processing",
    "DPS": "data-processing-and-statistics",
    "FIO": "file-io-and-system",
    "WNT": "web-and-networking",
    "CCA": "concurrency-and-async",
    "CAT": "crypto-auth-and-tokens",
    "DBS": "database-and-storage",
    "TCQ": "testing-and-code-quality",
    "ODP": "oop-and-design-patterns",
}

_PLACEHOLDER = re.compile(r"\{(task_id|task_name|title|description|category|category_name|task_set)\}")


def read_title_description(task_yaml: Path) -> tuple[str, str]:
    """Title and description as the CodeAssay driver reads them (``read_task`` in
    ``scripts/agents/openrouter_agent.py``), so the text is the text of the original prompt.

    The driver uses these regular expressions, not a YAML parser, and 85 of the 386 files are not
    valid YAML (e.g. a plain scalar that holds ": "). For a quoted or block-scalar description the
    text therefore keeps the quotes or the block indicator, as in the original prompt.
    """
    txt = task_yaml.read_text(encoding="utf-8")
    m1 = re.search(r"title:\s*(.+)", txt)
    m2 = re.search(r"description:\s*(.+)", txt, re.DOTALL)
    title = (m1.group(1).strip() if m1 else "").strip("\"' ")
    desc = (m2.group(1).strip() if m2 else "").strip()
    return title, desc


@dataclass(frozen=True)
class CodeAssayTask:
    task_id: str  # upstream identifier, e.g. "task018"
    path: Path  # tasks/python/<task_id> in the CodeAssay checkout
    title: str
    description: str
    category: str  # category code, e.g. "ADS"
    task_set: str  # "conference" (185 earlier tasks) or "extension" (201 new tasks)

    @property
    def number(self) -> int:
        return int(self.task_id.removeprefix("task"))

    @property
    def name(self) -> str:
        return f"{TASK_NAME_PREFIX}{self.task_id}"


class CodeAssayAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        codeassay_dir: Path | None = None,
    ):
        """
        Args:
            output_dir: The directory to write the generated tasks to.
            limit: Generate only the first N tasks (in the order of the task numbers).
            overwrite: Overwrite task directories that already exist.
            task_ids: Generate only these upstream task IDs (e.g. ``task018``).
            codeassay_dir: An existing CodeAssay checkout at the pinned commit. If omitted, the pinned
                release is cloned.
        """
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.codeassay_dir = Path(codeassay_dir) if codeassay_dir else None

    # ------------------------------------------------------------------ source
    @staticmethod
    def _git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], check=True, capture_output=True, text=True
            ).stdout.strip()
        except FileNotFoundError as exc:
            raise RuntimeError(
                "git is required to read the CodeAssay checkout"
            ) from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"git failed: {exc.stderr.strip()}") from exc

    def _source(self, tmp: Path) -> Path:
        """The CodeAssay checkout to read: ``codeassay_dir`` or a fresh clone, at the pinned commit."""
        root = self.codeassay_dir
        if root is None:
            root = tmp / "CodeAssay"
            self._git("-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1",
                      "--branch", CODEASSAY_REF, CODEASSAY_REPO_URL, str(root))
        head = self._git("-C", str(root), "rev-parse", "HEAD")
        if head != CODEASSAY_COMMIT:
            raise RuntimeError(f"{root} is at commit {head}, expected {CODEASSAY_COMMIT} ({CODEASSAY_REF})")
        changed = self._git("-C", str(root), "status", "--porcelain", "--", "tasks")
        if changed:
            raise RuntimeError(f"{root} has local changes under tasks/:\n{changed}")
        return root

    @staticmethod
    def load_tasks(root: Path) -> list[CodeAssayTask]:
        """All tasks of a CodeAssay checkout, sorted by task number."""
        categories: dict[str, tuple[str, str]] = {}
        for fname, task_set in (("categories.json", "conference"), ("categories_v2.json", "extension")):
            for tid, code in json.loads((root / "tasks" / fname).read_text(encoding="utf-8")).items():
                categories[tid] = (code, task_set)

        tasks = []
        for task_yaml in (root / "tasks" / "python").glob("*/task.yaml"):
            d = task_yaml.parent
            title, description = read_title_description(task_yaml)
            code, task_set = categories[d.name]
            tasks.append(
                CodeAssayTask(
                    task_id=d.name,
                    path=d,
                    title=title,
                    description=description,
                    category=code,
                    task_set=task_set,
                )
            )
        return sorted(tasks, key=lambda t: t.number)

    def _select(self, tasks: list[CodeAssayTask]) -> list[CodeAssayTask]:
        if self.task_ids:
            by_id = {t.task_id: t for t in tasks}
            missing = [tid for tid in self.task_ids if tid not in by_id]
            if missing:
                raise ValueError(f"unknown task IDs: {', '.join(missing)}")
            wanted = set(self.task_ids)
            tasks = [t for t in tasks if t.task_id in wanted]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        return tasks

    # --------------------------------------------------------------- rendering
    @staticmethod
    def _render(text: str, values: dict[str, str]) -> str:
        return _PLACEHOLDER.sub(lambda m: values[m.group(1)], text)

    def _write_task(self, task: CodeAssayTask) -> bool:
        out = self.output_dir / task.task_id
        if out.exists():
            if not self.overwrite:
                return False
            shutil.rmtree(out)
        shutil.copytree(TEMPLATE_DIR, out, ignore=shutil.ignore_patterns("__pycache__"))

        placeholders = {
            "task.toml": {
                "task_id": task.task_id,
                "task_name": task.name,
                # JSON string escapes are valid in a TOML basic string ("...").
                "title": json.dumps(task.title, ensure_ascii=False)[1:-1],
                "category": task.category,
                "category_name": CATEGORY_NAMES[task.category],
                "task_set": task.task_set,
            },
            "instruction.md": {"title": task.title, "description": task.description},
        }
        for name, values in placeholders.items():
            path = out / name
            path.write_text(self._render(path.read_text(encoding="utf-8"), values), encoding="utf-8")

        # Agent workspace (/app): title and description, the public tests and the stub, byte for byte.
        ws = out / "environment" / "workspace"
        (ws / "tests_public").mkdir(parents=True)
        (ws / "src").mkdir()
        shutil.copyfile(task.path / "task.yaml", ws / "task.yaml")
        shutil.copyfile(task.path / "tests_public" / "test_solution.py", ws / "tests_public" / "test_solution.py")
        (ws / "src" / "solution.py").write_text(STUB_SOLUTION, encoding="utf-8")

        # Oracle: the reference solution. Grading: the hidden tests.
        shutil.copyfile(task.path / "src" / "solution.py", out / "solution" / "solution.py")
        (out / "tests" / "tests_hidden").mkdir()
        shutil.copyfile(task.path / "tests_hidden" / "test_solution.py", out / "tests" / "tests_hidden" / "test_solution.py")

        for script in (out / "solution" / "solve.sh", out / "tests" / "test.sh"):
            script.chmod(0o755)
        return True

    # --------------------------------------------------------------------- run
    def run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="codeassay-") as tmp:
            tasks = self._select(self.load_tasks(self._source(Path(tmp))))
            self.output_dir.mkdir(parents=True, exist_ok=True)
            written = sum(self._write_task(t) for t in tasks)
        skipped = len(tasks) - written
        print(
            f"CodeAssay: wrote {written} task(s) to {self.output_dir}"
            + (f", kept {skipped} existing (use --overwrite to replace)" if skipped else "")
        )
