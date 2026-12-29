"""Core adapter translating eth-sri/mathconstruct problems into Harbor tasks."""

from __future__ import annotations

import importlib
import inspect
import json
import os
import random
import re
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

DEFAULT_UPSTREAM_REPO = "https://github.com/eth-sri/mathconstruct"
DEFAULT_UPSTREAM_REV = "17a60e015ad0ccc208880f7e918a5b54feca1083"
DEFAULT_VARIATIONS = 4

PRIMARY_DOMAINS = ("Number Theory", "Combinatorics", "Algebra", "Geometry")
PARITY_DOMAIN_QUOTAS = {
    "Number Theory": 9,
    "Combinatorics": 7,
    "Algebra": 3,
    "Geometry": 1,
}
PARITY_SEED = 42

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
ORACLE_HEREDOC_DELIMITER = "MATHCONSTRUCT_ORACLE_EOF"

VERIFIER_SHARED_FILES = (
    "parsing.py",
    "templates.py",
    "utils.py",
    "problems/problem.py",
    "problems/templates.py",
)


@dataclass(frozen=True)
class TaskRecord:
    """Resolved specification for a single MathConstruct Harbor task."""

    task_id: str
    problem_name: str
    variation_index: int
    is_original: bool
    domain: str
    difficulty: str
    source: str
    tags: tuple[str, ...]
    module_name: str
    class_name: str
    problem_file: Path
    param_values: dict[str, Any]
    statement: str
    formatting_instructions: str
    oracle_answer: str


def sanitize_task_id(raw: str) -> str:
    """Sanitize a task identifier into lowercase registry-safe kebab-case."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", raw.lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    if not cleaned:
        raise ValueError(f"Cannot sanitize empty task identifier from {raw!r}")
    return cleaned


def _toml_str(value: str) -> str:
    single_line = " ".join(str(value).split())
    return json.dumps(single_line, ensure_ascii=False)


def _toml_str_list(values: list[str] | tuple[str, ...]) -> str:
    return "[" + ", ".join(_toml_str(v) for v in values) + "]"


def _format_elem(value: Any) -> str:
    """Format a scalar or nested sequence element for MathConstruct's LaTeX parser."""
    if isinstance(value, Fraction):
        if value.denominator == 1:
            return str(value.numerator)
        return rf"\frac{{{value.numerator}}}{{{value.denominator}}}"
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float):
        return f"{value:.15g}"
    if isinstance(value, (list, tuple)):
        return "(" + ", ".join(_format_elem(v) for v in value) + ")"
    return str(value)


def format_solution_to_boxed(solution: Any, formatting_instructions: str) -> str:
    """Convert an upstream Python solution object into a \\boxed{...} LaTeX string."""
    fmt = formatting_instructions
    wants_matrix = any(tok in fmt for tok in ("pmatrix", "bmatrix", "array", "matrix"))

    if isinstance(solution, (int, float, Fraction, str)):
        inner = _format_elem(solution)
    elif isinstance(solution, (list, tuple)):
        if len(solution) == 0:
            inner = ""
        elif all(isinstance(el, (list, tuple)) for el in solution):
            is_3d = len(solution[0]) > 0 and all(
                isinstance(sub, (list, tuple)) for el in solution for sub in el
            )
            if is_3d:
                if any(tok in fmt for tok in ("pmatrix", "bmatrix", "array")):
                    matrices = []
                    for mat in solution:
                        rows = r" \\ ".join(
                            " & ".join(_format_elem(v) for v in row) for row in mat
                        )
                        matrices.append(rf"\begin{{pmatrix}} {rows} \end{{pmatrix}}")
                    inner = ", ".join(matrices)
                else:
                    inner = ", ".join(_format_elem(el) for el in solution)
            elif wants_matrix:
                rows = r" \\ ".join(
                    " & ".join(_format_elem(v) for v in row) for row in solution
                )
                inner = rf"\begin{{pmatrix}} {rows} \end{{pmatrix}}"
            else:
                inner = ", ".join(_format_elem(el) for el in solution)
        else:
            inner = ", ".join(_format_elem(v) for v in solution)
    else:
        inner = str(solution)

    boxed = rf"\boxed{{{inner}}}"
    if ORACLE_HEREDOC_DELIMITER in boxed:
        raise ValueError(
            f"Oracle answer unexpectedly contains heredoc delimiter {ORACLE_HEREDOC_DELIMITER}"
        )
    return boxed


def resolve_upstream_source(
    source_dir: Path | None = None,
    upstream_repo: str = DEFAULT_UPSTREAM_REPO,
    upstream_rev: str = DEFAULT_UPSTREAM_REV,
    cache_dir: Path | None = None,
) -> Path:
    """Return a local directory containing the pinned eth-sri/mathconstruct checkout."""
    if source_dir is not None:
        resolved = source_dir.expanduser().resolve()
        if not (resolved / "src" / "math_construct" / "problems" / "__init__.py").is_file():
            raise FileNotFoundError(
                f"Expected MathConstruct repository layout under {resolved} "
                "(missing src/math_construct/problems/__init__.py)"
            )
        return resolved

    cache_root = (
        cache_dir.expanduser().resolve()
        if cache_dir is not None
        else Path.home() / ".cache" / "harbor-mathconstruct-adapter"
    )
    extracted = cache_root / f"mathconstruct-{upstream_rev}"
    marker = extracted / "src" / "math_construct" / "problems" / "__init__.py"
    if marker.is_file():
        return extracted

    cache_root.mkdir(parents=True, exist_ok=True)
    archive_url = f"{upstream_repo.rstrip('/')}/archive/{upstream_rev}.tar.gz"

    with tempfile.TemporaryDirectory(dir=cache_root) as tmp_str:
        tmp_path = Path(tmp_str)
        archive_path = tmp_path / f"{upstream_rev}.tar.gz"
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                req = urllib.request.Request(
                    archive_url,
                    headers={"User-Agent": "harbor-mathconstruct-adapter/0.1.0"},
                )
                with urllib.request.urlopen(req, timeout=120) as resp, archive_path.open("wb") as out:
                    shutil.copyfileobj(resp, out)
                last_exc = None
                break
            except Exception as exc:  # pragma: no cover - network retry
                last_exc = exc
                if attempt == 3:
                    raise RuntimeError(
                        f"Failed to download MathConstruct archive from {archive_url}: {exc}"
                    ) from exc

        if last_exc is not None:  # pragma: no cover
            raise last_exc

        unpack_dir = tmp_path / "unpacked"
        unpack_dir.mkdir()
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(unpack_dir, filter="data")

        candidates = [p for p in unpack_dir.iterdir() if p.is_dir()]
        if len(candidates) != 1:
            raise RuntimeError(
                f"Expected a single root directory in {archive_url}, found {len(candidates)}"
            )
        if extracted.exists():
            shutil.rmtree(extracted)
        shutil.move(str(candidates[0]), str(extracted))

    if not marker.is_file():
        raise RuntimeError(f"Downloaded archive at {extracted} is missing MathConstruct sources")
    return extracted


def _primary_domain(tags: list[str]) -> str:
    for domain in PRIMARY_DOMAINS:
        if domain in tags:
            return domain
    return "Mathematics"


def _difficulty_from_tags(tags: list[str]) -> str:
    if "Is Simplified" in tags and "Is Original" not in tags and "Is Generalized" not in tags:
        return "medium"
    return "hard"


def select_parity_problem_names(problem_classes: list[type]) -> set[str]:
    """Deterministically select 20 domain-stratified problem classes for parity evaluation."""
    by_domain: dict[str, list[type]] = {d: [] for d in PRIMARY_DOMAINS}
    for cls in sorted(problem_classes, key=lambda c: c.config.name):
        tags = [t.value for t in cls.config.tags]
        dom = _primary_domain(tags)
        if dom in by_domain:
            by_domain[dom].append(cls)

    rng = random.Random(PARITY_SEED)
    selected: set[str] = set()
    for domain, quota in PARITY_DOMAIN_QUOTAS.items():
        pool = list(by_domain[domain])
        rng.shuffle(pool)
        for cls in pool[:quota]:
            selected.add(cls.config.name)
    return selected


class MathConstructAdapter:
    """Generate Harbor task directories from a pinned eth-sri/mathconstruct checkout."""

    def __init__(
        self,
        output_dir: Path,
        source_dir: Path | None = None,
        upstream_repo: str = DEFAULT_UPSTREAM_REPO,
        upstream_rev: str = DEFAULT_UPSTREAM_REV,
        split: str = "full",
        n_variations: int = DEFAULT_VARIATIONS,
        verify_oracles: bool = True,
        overwrite: bool = False,
        cache_dir: Path | None = None,
    ) -> None:
        if split not in ("full", "original", "parity"):
            raise ValueError(f"Unsupported split {split!r}; expected one of: full, original, parity")
        if n_variations < 1:
            raise ValueError(f"n_variations must be >= 1, got {n_variations}")

        self.output_dir = output_dir.expanduser().resolve()
        self.upstream_repo = upstream_repo
        self.upstream_rev = upstream_rev
        self.split = split
        self.n_variations = 1 if split == "original" else n_variations
        self.verify_oracles = verify_oracles
        self.overwrite = overwrite
        self.source_dir = resolve_upstream_source(
            source_dir=source_dir,
            upstream_repo=upstream_repo,
            upstream_rev=upstream_rev,
            cache_dir=cache_dir,
        )
        self._pkg_root = self.source_dir / "src" / "math_construct"
        self._problem_classes = self._load_problem_classes()

    def _load_problem_classes(self) -> list[type]:
        src_root = str(self.source_dir / "src")
        if src_root not in sys.path:
            sys.path.insert(0, src_root)

        # Ensure imports resolve against the requested source_dir if reloaded in tests.
        existing = sys.modules.get("math_construct")
        if existing is not None and getattr(existing, "__file__", None):
            loaded_root = Path(existing.__file__).resolve().parent.parent
            if loaded_root != (self.source_dir / "src").resolve():
                for mod_name in list(sys.modules):
                    if mod_name == "math_construct" or mod_name.startswith("math_construct."):
                        del sys.modules[mod_name]

        problems_mod = importlib.import_module("math_construct.problems")
        classes = problems_mod.get_all_problem_classes(include_backups=False)
        return sorted(classes, key=lambda c: c.config.name)

    def collect_tasks(
        self,
        task_ids: list[str] | None = None,
        limit: int | None = None,
    ) -> list[TaskRecord]:
        """Deterministically enumerate MathConstruct task records for the configured split."""
        selected_classes = list(self._problem_classes)
        if self.split == "parity":
            parity_names = select_parity_problem_names(selected_classes)
            selected_classes = [c for c in selected_classes if c.config.name in parity_names]

        normalized_filters: set[str] | None = None
        if task_ids:
            normalized_filters = set()
            for raw in task_ids:
                item = raw.strip()
                if not item:
                    continue
                if item.startswith("eth-sri/mathconstruct-"):
                    item = item[len("eth-sri/mathconstruct-") :]
                elif item.startswith("mathconstruct/"):
                    item = item[len("mathconstruct/") :]
                normalized_filters.add(sanitize_task_id(item))

        records: list[TaskRecord] = []
        for cls in selected_classes:
            problem_name = sanitize_task_id(cls.config.name)
            if normalized_filters is not None and (
                problem_name not in normalized_filters
                and not any(f.startswith(f"{problem_name}-v") for f in normalized_filters)
            ):
                continue

            instances = cls.generate_multiple(self.n_variations)
            problem_file = Path(inspect.getfile(cls)).resolve()
            rel_module = problem_file.relative_to(self.source_dir / "src").with_suffix("")
            module_name = ".".join(rel_module.parts)
            tags = tuple(t.value for t in cls.config.tags)
            domain = _primary_domain(list(tags))
            difficulty = _difficulty_from_tags(list(tags))
            source_label = cls.config.source or cls.config.name

            for variation_index, inst in enumerate(instances):
                task_id = sanitize_task_id(f"{problem_name}-v{variation_index}")
                if (
                    normalized_filters is not None
                    and task_id not in normalized_filters
                    and problem_name not in normalized_filters
                ):
                    continue

                solution = inst.get_solution()
                if solution is None:
                    raise RuntimeError(
                        f"Upstream problem {task_id} returned None from get_solution()"
                    )
                formatting = inst.get_formatting()
                oracle_answer = format_solution_to_boxed(solution, formatting)

                if self.verify_oracles:
                    _, is_correct, details = inst.parse_and_check(
                        [{"role": "assistant", "content": oracle_answer}]
                    )
                    if not is_correct:
                        raise RuntimeError(
                            f"Oracle round-trip failed for {task_id}: {details}"
                        )

                param_values = inst.to_json()["param_values"]
                records.append(
                    TaskRecord(
                        task_id=task_id,
                        problem_name=problem_name,
                        variation_index=variation_index,
                        is_original=bool(inst.is_original()),
                        domain=domain,
                        difficulty=difficulty,
                        source=source_label,
                        tags=tags,
                        module_name=module_name,
                        class_name=cls.__name__,
                        problem_file=problem_file,
                        param_values=param_values,
                        statement=str(inst),
                        formatting_instructions=formatting,
                        oracle_answer=oracle_answer,
                    )
                )

                if limit is not None and len(records) >= limit:
                    return records

        return records

    def _copy_verifier_pkg(self, tests_dir: Path, record: TaskRecord) -> None:
        """Vendor ONLY the minimal upstream verifier files + single problem module into tests/."""
        pkg_dest = tests_dir / "verifier_pkg" / "math_construct"
        pkg_dest.mkdir(parents=True, exist_ok=True)
        (pkg_dest / "__init__.py").write_text("", encoding="utf-8")
        (pkg_dest / "problems").mkdir(parents=True, exist_ok=True)
        (pkg_dest / "problems" / "__init__.py").write_text("", encoding="utf-8")

        for rel_str in VERIFIER_SHARED_FILES:
            src_file = self._pkg_root / rel_str
            dst_file = pkg_dest / rel_str
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

        rel_problem = record.problem_file.relative_to(self._pkg_root)
        dst_problem = pkg_dest / rel_problem
        dst_problem.parent.mkdir(parents=True, exist_ok=True)
        init_file = dst_problem.parent / "__init__.py"
        if not init_file.exists():
            init_file.write_text("", encoding="utf-8")
        shutil.copy2(record.problem_file, dst_problem)

    def write_task(self, record: TaskRecord) -> Path:
        """Render one Harbor task directory from task-template/."""
        task_dir = self.output_dir / record.task_id
        if task_dir.exists():
            if not self.overwrite:
                return task_dir
            shutil.rmtree(task_dir)

        env_dir = task_dir / "environment"
        sol_dir = task_dir / "solution"
        tests_dir = task_dir / "tests"
        env_dir.mkdir(parents=True, exist_ok=True)
        sol_dir.mkdir(parents=True, exist_ok=True)
        tests_dir.mkdir(parents=True, exist_ok=True)

        # 1. task.toml
        tag_slugs = [sanitize_task_id(t) for t in record.tags]
        all_tags = list(dict.fromkeys(["mathconstruct", "constructive-proof", *tag_slugs]))
        task_toml_tpl = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        task_toml = (
            task_toml_tpl.replace("{task_id}", record.task_id)
            .replace("{difficulty}", record.difficulty)
            .replace("{domain}", record.domain)
            .replace("{problem_name}", record.problem_name)
            .replace("{variation_index}", str(record.variation_index))
            .replace("{is_original}", "true" if record.is_original else "false")
            .replace("{source}", json.dumps(" ".join(record.source.split()), ensure_ascii=False)[1:-1])
            .replace("{upstream_revision}", self.upstream_rev)
            .replace("{tags_toml}", _toml_str_list(all_tags))
        )
        (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        # 2. instruction.md
        instr_tpl = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
        instr = instr_tpl.replace("{problem_statement}", record.statement).replace(
            "{formatting_instructions}", record.formatting_instructions
        )
        (task_dir / "instruction.md").write_text(instr, encoding="utf-8")

        # 3. environment/Dockerfile (strictly clean — no solutions or verifiers)
        shutil.copy2(
            TEMPLATE_DIR / "environment" / "Dockerfile",
            env_dir / "Dockerfile",
        )

        # 4. solution/solve.sh
        solve_tpl = (TEMPLATE_DIR / "solution" / "solve.sh").read_text(encoding="utf-8")
        solve_path = sol_dir / "solve.sh"
        solve_path.write_text(
            solve_tpl.replace("{oracle_answer}", record.oracle_answer),
            encoding="utf-8",
        )
        solve_path.chmod(solve_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        # 5. tests/test.sh, tests/verify.py, tests/problem_spec.json, tests/verifier_pkg/
        test_sh_dst = tests_dir / "test.sh"
        shutil.copy2(TEMPLATE_DIR / "tests" / "test.sh", test_sh_dst)
        test_sh_dst.chmod(
            test_sh_dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        )
        shutil.copy2(TEMPLATE_DIR / "tests" / "verify.py", tests_dir / "verify.py")

        spec = {
            "task_id": record.task_id,
            "problem_name": record.problem_name,
            "variation_index": record.variation_index,
            "is_original": record.is_original,
            "module_name": record.module_name,
            "class_name": record.class_name,
            "param_values": record.param_values,
            "upstream_revision": self.upstream_rev,
        }
        (tests_dir / "problem_spec.json").write_text(
            json.dumps(spec, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self._copy_verifier_pkg(tests_dir, record)
        return task_dir

    def run(
        self,
        task_ids: list[str] | None = None,
        limit: int | None = None,
    ) -> list[Path]:
        """Generate all selected Harbor task directories and return their paths."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        records = self.collect_tasks(task_ids=task_ids, limit=limit)
        written: list[Path] = []
        for record in records:
            written.append(self.write_task(record))
        return written


def summarize_harbor_job(job_dir: Path) -> dict[str, Any]:
    """Compute micro-accuracy and upstream MathConstruct macro avg_acc / all_correct."""
    per_problem: dict[str, list[float]] = {}
    all_rewards: list[float] = []
    n_errors = 0

    for result_file in sorted(job_dir.glob("*/result.json")):
        if result_file.parent.name == job_dir.name:
            continue
        data = json.loads(result_file.read_text(encoding="utf-8"))
        task_name = data.get("task_name", result_file.parent.name)
        if data.get("exception_info"):
            n_errors += 1
        rewards = (data.get("verifier_result") or {}).get("rewards") or {}
        reward = float(rewards.get("reward", 0.0))
        all_rewards.append(reward)

        # Strip -v<idx> suffix to recover upstream problem class name.
        problem_name = re.sub(r"-v\d+$", "", task_name)
        per_problem.setdefault(problem_name, []).append(reward)

    if not all_rewards:
        return {
            "n_trials": 0,
            "n_problem_classes": 0,
            "n_errors": n_errors,
            "micro_acc": 0.0,
            "avg_acc": 0.0,
            "all_correct": 0.0,
        }

    class_accs = [sum(vals) / len(vals) for vals in per_problem.values()]
    class_all_correct = [all(v >= 1.0 for v in vals) for vals in per_problem.values()]
    return {
        "n_trials": len(all_rewards),
        "n_problem_classes": len(per_problem),
        "n_errors": n_errors,
        "micro_acc": sum(all_rewards) / len(all_rewards),
        "avg_acc": sum(class_accs) / len(class_accs),
        "all_correct": sum(class_all_correct) / len(class_all_correct),
    }


def _default_output_dir(split: str) -> Path:
    base = Path("datasets") / ("mathconstruct" if split == "full" else f"mathconstruct-{split}")
    return Path(os.getcwd()) / base
