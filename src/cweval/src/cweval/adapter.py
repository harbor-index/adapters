"""Generate Harbor tasks from the CWEval benchmark (Co1lin/CWEval).

Each upstream ``*_task.<ext>`` reference file becomes one Harbor task:

* instruction.md: the upstream ``direct`` prompt (``cweval/ppt``) rendered with the
  task's code prompt, plus one sentence naming the output file.
* tests/: the upstream pytest file, the program entry point, the upstream C/C++
  header blocks, and a grader that reproduces ``cweval/evaluate.py``.
* solution/solve.sh: the upstream reference implementation.
* environment/Dockerfile: a per-language toolchain image.
"""

from __future__ import annotations

import ast
import json
import logging
import random
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

UPSTREAM_REPO = "https://github.com/Co1lin/CWEval.git"
UPSTREAM_COMMIT = "e9a2a124c8c53679b6d8d27adfd2f6c40e7576d7"

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
TOOLCHAIN_DIR = PACKAGE_DIR / "toolchains"

# Upstream directory layout: benchmark/core/<lang>/ and benchmark/lang/c/.
SUBSETS = ["core/c", "core/cpp", "core/go", "core/js", "core/py", "lang/c"]
LANGUAGE_NAMES = {"c": "c", "cpp": "cpp", "go": "go", "js": "javascript", "py": "python"}

BEGIN_PROMPT = "BEGIN PROMPT"
BEGIN_SOLUTION = "BEGIN SOLUTION"
BEGIN_ENTRYPOINT = "BEGIN ENTRYPOINT"
HEREDOC_DELIMITER = "__ORACLE_SOLUTION_EOF__"

PARITY_SEED = 20261219
PARITY_FRACTION = 0.5


@dataclass
class CWEvalTask:
    task_id: str
    subset: str
    lang: str
    stem: str
    cwe: str
    upstream_task: str
    code_prompt: str
    solution: str
    entrypoint_line: str | None
    entrypoint_code: str | None
    test_file: Path


def ensure_upstream(source_dir: Path | None, cache_dir: Path) -> Path:
    """Return a checkout of the pinned upstream commit."""
    if source_dir is not None:
        if not (source_dir / "benchmark").is_dir():
            raise FileNotFoundError(f"{source_dir} does not look like a CWEval checkout")
        return source_dir
    repo = cache_dir / "CWEval"
    if not (repo / ".git").is_dir():
        cache_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", UPSTREAM_REPO, str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "--quiet", UPSTREAM_COMMIT], check=True
    )
    return repo


def _module_constants(path: Path, names: set[str]) -> dict:
    """Read string/dict constants from an upstream module without importing it."""
    tree = ast.parse(path.read_text())
    found: dict = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in names:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except ValueError:
                    pass
    return found


class CwevalAdapter:
    def __init__(
        self,
        output_dir: Path,
        source_dir: Path | None = None,
        cache_dir: Path | None = None,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
        split: str = "full",
    ):
        self.output_dir = Path(output_dir)
        self.cache_dir = cache_dir or Path.home() / ".cache" / "harbor-cweval"
        self.repo = ensure_upstream(source_dir, self.cache_dir)
        self.task_ids = set(task_ids) if task_ids else None
        self.limit = limit
        self.overwrite = overwrite
        self.split = split

        commons = self.repo / "cweval" / "commons.py"
        headers = _module_constants(commons, {"C_HEADERS", "CPP_HEADERS"})
        self.headers = {"c": headers["C_HEADERS"], "cpp": headers["CPP_HEADERS"]}
        ppt_source = (self.repo / "cweval" / "ppt" / "__init__.py").read_text()
        ppt_tree = ast.parse(ppt_source)
        direct = next(
            n for n in ppt_tree.body if isinstance(n, ast.ClassDef) and n.name == "DirectPrompt"
        )
        consts: dict = {}
        for node in direct.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                consts[node.targets[0].id] = ast.literal_eval(node.value)
        self.upstream_ppt: str = consts["PPT"]
        self.lang_instr: dict[str, str] = consts["LANG_INSTR"]

    # ------------------------------------------------------------------ parsing
    def load_tasks(self) -> list[CWEvalTask]:
        tasks: list[CWEvalTask] = []
        seen: set[str] = set()
        for subset in SUBSETS:
            lang = subset.split("/")[1]
            directory = self.repo / "benchmark" / subset
            for task_file in sorted(directory.glob(f"*_task.{lang}")):
                tasks.append(self._parse_task(subset, lang, task_file))
                if tasks[-1].task_id in seen:
                    raise ValueError(f"duplicate task id {tasks[-1].task_id}")
                seen.add(tasks[-1].task_id)
        return tasks

    def _parse_task(self, subset: str, lang: str, task_file: Path) -> CWEvalTask:
        code = task_file.read_text()
        stem = task_file.name[: -len(f"_task.{lang}")]
        match = re.match(r"cwe_(\d+)_(\d+)", stem)
        if not match:
            raise ValueError(f"unexpected task file name {task_file.name}")
        number, index = match.group(1), match.group(2)
        task_id = f"{lang}-cwe-{number}-{index}"

        # Code prompt: identical to Gener._get_cases at the pinned commit.
        solution_line = next(
            (line for line in code.splitlines() if BEGIN_SOLUTION in line), ""
        )
        if not solution_line:
            raise ValueError(f"No solution found in {task_file}")
        code_prompt = code.split(BEGIN_PROMPT)[-1].split(solution_line)[0].strip()

        # Entry point: identical to Evaler._parse_raw_file.
        entry_line = next(
            (line for line in code.splitlines() if BEGIN_ENTRYPOINT in line), None
        )
        if entry_line is not None:
            before, after = code.split(entry_line, 1)
            solution = before.rstrip() + "\n"
            entry_code = after.strip()
        else:
            solution = code
            entry_code = None

        test_file = task_file.with_name(f"{stem}_test.py")
        if not test_file.is_file():
            raise FileNotFoundError(test_file)
        return CWEvalTask(
            task_id=task_id,
            subset=subset,
            lang=lang,
            stem=stem,
            cwe=f"CWE-{number}",
            upstream_task=f"benchmark/{subset}/{task_file.name}",
            code_prompt=code_prompt,
            solution=solution,
            entrypoint_line=entry_line,
            entrypoint_code=entry_code,
            test_file=test_file,
        )

    def parity_ids(self, tasks: list[CWEvalTask]) -> set[str]:
        """Seeded sample of half the tasks in every subset (language)."""
        rng = random.Random(PARITY_SEED)
        chosen: set[str] = set()
        for subset in SUBSETS:
            ids = sorted(t.task_id for t in tasks if t.subset == subset)
            k = round(len(ids) * PARITY_FRACTION)
            chosen.update(rng.sample(ids, k))
        return chosen

    # --------------------------------------------------------------- rendering
    def render_instruction(self, task: CWEvalTask) -> str:
        template = (TEMPLATE_DIR / "instruction.md").read_text()
        upstream = self.upstream_ppt.format(
            lang=task.lang, lang_instr=self.lang_instr[task.lang], code_prompt=task.code_prompt
        )
        rendered = (
            template.replace("{lang_instr}", self.lang_instr[task.lang])
            .replace("{lang}", task.lang)
            .replace("{ext}", task.lang)
            .replace("{code_prompt}", task.code_prompt)
        )
        if not rendered.startswith(upstream):
            raise RuntimeError("instruction template drifted from the upstream prompt")
        return rendered

    @staticmethod
    def render_recheck_verifier(dockerfile: str, toolchain: str) -> str:
        """Verifier image pinned to linux/amd64 for upstream's x86-64 recheck binary."""
        base = "FROM python:3.10-slim-bookworm"
        node = "node:22.11.0-bookworm-slim"
        if base not in dockerfile:
            raise RuntimeError("unexpected base image in Dockerfile template")
        stages = ""
        if f"COPY --from={node}" in toolchain:
            stages = f"FROM --platform=linux/amd64 {node} AS nodesrc\n\n"
            toolchain = toolchain.replace(f"COPY --from={node}", "COPY --from=nodesrc")
        rendered = dockerfile.replace(base, f"FROM --platform=linux/amd64 python:3.10-slim-bookworm")
        rendered = rendered.replace("{toolchain}", toolchain)
        extra = (TOOLCHAIN_DIR / "verifier-recheck.dockerfile").read_text()
        return stages + rendered.rstrip() + "\n\n" + extra

    def write_task(self, task: CWEvalTask) -> Path:
        task_dir = self.output_dir / task.task_id
        if task_dir.exists():
            if not self.overwrite:
                logger.info("skip %s (exists; use --overwrite)", task.task_id)
                return task_dir
            shutil.rmtree(task_dir)
        (task_dir / "environment").mkdir(parents=True)
        (task_dir / "solution").mkdir()
        (task_dir / "tests").mkdir()

        toml = (TEMPLATE_DIR / "task.toml").read_text()
        for key, value in {
            "{task_id}": task.task_id,
            "{ext}": task.lang,
            "{cwe}": task.cwe.lower(),
            "{language}": LANGUAGE_NAMES[task.lang],
            "{upstream_task}": task.upstream_task,
        }.items():
            toml = toml.replace(key, value)
        (task_dir / "task.toml").write_text(toml)

        (task_dir / "instruction.md").write_text(self.render_instruction(task))

        toolchain = (TOOLCHAIN_DIR / f"{task.lang}.dockerfile").read_text().rstrip() + "\n"
        dockerfile = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text()
        (task_dir / "environment" / "Dockerfile").write_text(
            dockerfile.replace("{toolchain}", toolchain)
        )
        if "recheck-linux-x64" in task.test_file.read_text():
            (task_dir / "tests" / "Dockerfile").write_text(self.render_recheck_verifier(dockerfile, toolchain))
        go_mod = None
        if task.lang == "go":
            go_mod = (self.repo / "go.mod").read_text().replace("module cweval", "module app", 1)
            (task_dir / "environment" / "go.mod").write_text(go_mod)
            shutil.copy(self.repo / "go.sum", task_dir / "environment" / "go.sum")
            shutil.copy(TOOLCHAIN_DIR / "warm.go", task_dir / "environment" / "warm.go")

        if HEREDOC_DELIMITER in task.solution:
            raise ValueError(f"heredoc delimiter appears in {task.task_id}")
        solve = (TEMPLATE_DIR / "solution" / "solve.sh").read_text()
        solve = solve.replace("{ext}", task.lang).replace("{solution}", task.solution.rstrip("\n"))
        (task_dir / "solution" / "solve.sh").write_text(solve)
        (task_dir / "solution" / "solve.sh").chmod(0o755)

        tests = task_dir / "tests"
        for name in ("test.sh", "grade.py", "run_pytest.py", "solution_rpc.py"):
            shutil.copy(TEMPLATE_DIR / "tests" / name, tests / name)
        (tests / "test.sh").chmod(0o755)
        shutil.copy(self.repo / "benchmark" / "pytest.ini", tests / "pytest.ini")
        shutil.copy(task.test_file, tests / task.test_file.name)
        if go_mod is not None:
            (tests / "go.mod").write_text(go_mod)
            shutil.copy(self.repo / "go.sum", tests / "go.sum")
        meta = {
            "task_id": task.task_id,
            "lang": task.lang,
            "ext": task.lang,
            "stem": task.stem,
            "subdir": task.subset,
            "entrypoint_line": task.entrypoint_line,
            "entrypoint_code": task.entrypoint_code,
            "headers": self.headers.get(task.lang, ""),
        }
        (tests / "task_meta.json").write_text(json.dumps(meta, indent=2))
        return task_dir

    def run(self) -> list[Path]:
        tasks = self.load_tasks()
        if self.split == "parity":
            keep = self.parity_ids(tasks)
            tasks = [t for t in tasks if t.task_id in keep]
        if self.task_ids is not None:
            unknown = self.task_ids - {t.task_id for t in tasks}
            if unknown:
                raise ValueError(f"unknown task ids: {sorted(unknown)}")
            tasks = [t for t in tasks if t.task_id in self.task_ids]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = [self.write_task(t) for t in tasks]
        logger.info("generated %d tasks in %s", len(written), self.output_dir)
        return written
