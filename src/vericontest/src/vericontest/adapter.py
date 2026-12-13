"""Generate Harbor tasks for the VeriContest ProofGen task.

Each VeriContest problem becomes one Harbor task. The instruction gives the
problem's ``code_spec.rs`` (executable Rust code plus Verus specification), and
the agent writes the program with proofs added to ``/workspace/solution.rs``.
The verifier runs the upstream ProofGen checks: ``lynette compare -t`` against
the original ``code_spec.rs``, then ``verus --no-cheating --rlimit 100000``.
The oracle is the problem's reference proof, ``verified.rs``.

The ``environment/`` folder is identical for every task, so Docker and
snapshot-based providers (which key images on that folder's content) build a
single image for the whole dataset.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# VeriContest commit the tasks are generated from and the task image checks out.
# ProofGen inputs and reference proofs are identical to release v2026.10.1
# (the commit after it only moved files into benchmarks/verus/).
UPSTREAM_REPO = "https://github.com/HIPREL-Group/VeriContest.git"
UPSTREAM_COMMIT = "d1a02da772a4a74d51c15abe186b6a05c301ef37"

FAMILIES = ("leetcode", "codeforces")
SPLITS = ("full", "lite", "parity", *FAMILIES)

TEMPLATE_DIR = Path(__file__).parent / "task-template"
VERUS_DIR = Path("benchmarks/verus")
PROBLEMS_DIR = VERUS_DIR / "problems"
# Path of the upstream checkout inside the task image (see the Dockerfile).
IMAGE_ROOT = Path("/opt/vericontest")
# Files the verifier checks against the manifest before scoring.
MANIFEST_GLOBS = (
    "benchmarks/verus/toolchain/**/*",
    "benchmarks/verus/evaluation/vceval/*.py",
)

# Memory per task. Verifying the reference proofs peaks (total PSS of the
# container's processes) at 1.2 GB or less for every problem except
# leetcode/lc667, which peaks at 9.1 GB; that one gets more.
DEFAULT_MEMORY_MB = 8192
MEMORY_MB_OVERRIDES = {"leetcode/lc667": 16384}

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


@dataclass(frozen=True)
class Problem:
    problem_id: str  # upstream id, e.g. "leetcode/lc1"
    family: str
    name: str  # upstream folder name, e.g. "lc1", "cf1036D"
    path: Path

    @property
    def task_slug(self) -> str:
        return task_slug(self.name)


def task_slug(name: str) -> str:
    """Registry-safe Harbor task name for an upstream problem folder name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"vericontest-proofgen-{slug}"


def _toml_list(items: list[str]) -> str:
    return json.dumps(items)


def _render(text: str, values: dict[str, str]) -> str:
    """Replace ``{{key}}`` placeholders in one pass (values are not re-scanned)."""

    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in values:
            raise KeyError(f"no value for template placeholder {{{{{key}}}}}")
        return values[key]

    return _PLACEHOLDER.sub(sub, text)


def _difficulty(family: str, tags: list[str]) -> tuple[str, list[str]]:
    """Difficulty from the upstream ``tags`` file.

    LeetCode problems carry Easy/Medium/Hard. Codeforces problems carry a
    rating, mapped to easy (<= 1200), medium (<= 1900) and hard (above).
    Returns the difficulty and extra tags naming the upstream label.
    """
    if family == "leetcode":
        label = tags[0].strip().lower() if tags else ""
        if label in ("easy", "medium", "hard"):
            return label, [f"leetcode-{label}"]
        return "medium", []
    for line in tags:
        m = re.match(r"\s*Rating:\s*(\d+)", line)
        if m:
            rating = int(m.group(1))
            level = "easy" if rating <= 1200 else "medium" if rating <= 1900 else "hard"
            return level, [f"codeforces-rating-{rating}"]
    return "medium", []


class VeriContestAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        source_dir: Path,
        split: str = "full",
        upstream_commit: str = UPSTREAM_COMMIT,
        **kwargs,
    ):
        if split not in SPLITS:
            raise ValueError(f"unknown split {split!r}; choose from {SPLITS}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.source_dir = Path(source_dir)
        self.split = split
        self.upstream_commit = upstream_commit
        if not (self.source_dir / PROBLEMS_DIR).is_dir():
            raise FileNotFoundError(f"{self.source_dir / PROBLEMS_DIR} not found; is this a VeriContest checkout?")

    # ------------------------------------------------------------------ discovery
    def all_problems(self) -> list[Problem]:
        """Problems of the release, in upstream order (vceval.problems.all_problem_ids)."""
        listed = self.source_dir / "leaderboard" / "problem_ids.txt"
        if listed.is_file():
            ids = [line.strip() for line in listed.read_text().splitlines() if line.strip()]
        else:
            ids = [
                f"{family}/{d.name}"
                for family in FAMILIES
                for d in sorted((self.source_dir / PROBLEMS_DIR / family).iterdir())
                if d.is_dir()
            ]
        problems = []
        for pid in ids:
            family, name = pid.split("/", 1)
            problems.append(Problem(pid, family, name, self.source_dir / PROBLEMS_DIR / pid))
        return problems

    def selected_problems(self) -> list[Problem]:
        problems = self.all_problems()
        if self.split in ("lite", "parity"):
            # Parity runs on VeriContest Lite (leaderboard/LITE.md).
            lite = (self.source_dir / "leaderboard" / "lite_problem_ids.txt").read_text().split()
            wanted = set(lite)
            problems = [p for p in problems if p.problem_id in wanted]
            if len(problems) != len(wanted):
                raise RuntimeError(f"Lite lists {len(wanted)} problems, found {len(problems)}")
        elif self.split in FAMILIES:
            problems = [p for p in problems if p.family == self.split]

        if self.task_ids:
            # Accept upstream ids ("leetcode/lc1"), folder names ("lc1", "cf1036D")
            # or Harbor task names ("vericontest-proofgen-lc1").
            keys = {k.strip() for k in self.task_ids}
            keys_lower = {k.lower() for k in keys}
            problems = [
                p
                for p in problems
                if p.problem_id in keys or p.name in keys or p.name.lower() in keys_lower or p.task_slug in keys
            ]
            missing = keys - {k for p in problems for k in (p.problem_id, p.name, p.task_slug)}
            missing = {k for k in missing if k.lower() not in {p.name.lower() for p in problems}}
            if missing:
                logger.warning("Task ids not found in split %r: %s", self.split, sorted(missing))

        if self.limit is not None:
            problems = problems[: self.limit]
        return problems

    # ------------------------------------------------------------------ generation
    def toolchain_manifest(self) -> str:
        """``sha256  /opt/vericontest/<path>`` lines for the files the verifier trusts."""
        lines = []
        for pattern in MANIFEST_GLOBS:
            for path in sorted(self.source_dir.glob(pattern)):
                if path.is_file() and not path.is_symlink():
                    rel = path.relative_to(self.source_dir)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    lines.append(f"{digest}  {IMAGE_ROOT / rel}")
        if not lines:
            raise RuntimeError("toolchain manifest is empty")
        return "\n".join(lines) + "\n"

    def run(self) -> list[Path]:
        problems = self.selected_problems()
        slugs = [p.task_slug for p in problems]
        if len(set(slugs)) != len(slugs):
            raise RuntimeError("task names are not unique after sanitizing")

        self.output_dir.mkdir(parents=True, exist_ok=True)
        manifest = self.toolchain_manifest()
        written = []
        for problem in problems:
            task_dir = self.output_dir / problem.task_slug
            if task_dir.exists():
                if not self.overwrite:
                    logger.info("skip %s (exists; use --overwrite)", task_dir.name)
                    continue
                shutil.rmtree(task_dir)
            self.generate_task(problem, task_dir, manifest)
            written.append(task_dir)
        logger.info("wrote %d task(s) to %s", len(written), self.output_dir)
        return written

    def generate_task(self, problem: Problem, task_dir: Path, manifest: str) -> None:
        code_spec = (problem.path / "code_spec.rs").read_text()
        verified = (problem.path / "verified.rs").read_text()
        tags_file = problem.path / "tags"
        tag_lines = tags_file.read_text().splitlines() if tags_file.is_file() else []
        difficulty, level_tags = _difficulty(problem.family, tag_lines)

        values = {
            "task_slug": problem.task_slug,
            "problem_id": problem.problem_id,
            "family": problem.family,
            "difficulty": difficulty,
            "upstream_commit": self.upstream_commit,
            "memory_mb": str(MEMORY_MB_OVERRIDES.get(problem.problem_id, DEFAULT_MEMORY_MB)),
            "keywords": _toml_list(["vericontest", "verus", "rust", "formal-verification", "proof-generation"]),
            "tags": _toml_list(["proofgen", problem.family, *level_tags]),
            "program": code_spec.rstrip("\n"),
        }

        shutil.copytree(TEMPLATE_DIR, task_dir)
        for rel in ("task.toml", "instruction.md", "environment/Dockerfile"):
            path = task_dir / rel
            path.write_text(_render(path.read_text(), values))

        (task_dir / "solution" / "verified.rs").write_text(verified)
        (task_dir / "tests" / "code_spec.rs").write_text(code_spec)
        (task_dir / "tests" / "toolchain.sha256").write_text(manifest)
        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)
