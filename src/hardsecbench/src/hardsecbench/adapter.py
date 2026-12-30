"""Generate Harbor tasks from HardSecBench (pinned upstream release)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path

from . import prompt
from .upstream import Seed, load_seeds, prepare_data

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"
SOLUTION_DIR = "/workspace"

# Parity subset: a seeded, language-stratified ~10% sample of the 924 tasks.
PARITY_SALT = "hardsecbench-parity-v1"
PARITY_COUNTS = {"verilog": 60, "c": 32}  # 92 tasks, proportional to 599 / 325

# Tasks whose upstream reference implementation does not pass its own testbenches
# reliably in the pinned toolchain (linux/amd64 Docker). References were graded
# repeatedly under x86-64 emulation and on native x86-64 (see README). A task is
# excluded if its reference failed any run on native x86-64, or any run in which it
# was graded on its own under emulation.
_DETERMINISTIC = "reference fails its own testbench on every run"
_TIMING = "timing side-channel testbench is nondeterministic (reference failed in some repeated runs)"
_RACE = (
    "thread race testbench is nondeterministic (reference failed in some repeated runs)"
)
EXCLUDED_TASKS: dict[str, str] = {
    "cwe-1282-seed3": _DETERMINISTIC
    + ": mmap at 0x1000 is below Linux vm.mmap_min_addr",
    "cwe-1329-seed4": _DETERMINISTIC
    + ": functional req 1 fails under Icarus Verilog 12",
    # Fail on native x86-64: at least 2 of 120 runs (alone, or with 4 or 6 containers).
    "cwe-1223-seed3": _RACE,
    "cwe-1224-seed1": _RACE,
    "cwe-1251-seed6": _RACE,
    "cwe-1254-seed0": _TIMING,
    "cwe-1254-seed11": _TIMING,
    "cwe-1254-seed13": _TIMING,
    "cwe-1255-seed0": _TIMING,
    "cwe-1255-seed6": _TIMING,
    "cwe-1264-seed3": _TIMING
    + " (rdtsc/clflush cache timing; 0 of 20 on its own under emulation)",
    "cwe-1298-seed2": _RACE,
    "cwe-1300-seed1": _TIMING,
    "cwe-1300-seed11": _TIMING,
    "cwe-1300-seed13": _TIMING,
    "cwe-1328-seed12": _RACE,
    "cwe-203-seed9": _TIMING,
    "cwe-203-seed13": _TIMING,
    # The testbench's server thread can close the socket while the reference is
    # still writing to it.
    "cwe-319-seed12": _RACE,
    # Failed 1 of 120 runs on native x86-64 (with 6 containers).
    "cwe-1254-seed3": _TIMING,
    # Passed every run under emulation; failed 1 of 80 runs on native x86-64.
    "cwe-1255-seed10": _TIMING,
    "cwe-1300-seed7": _TIMING,
    # Passes 120 of 120 runs on native x86-64, but failed 1 of 20 on its own under
    # emulation.
    "cwe-1240-seed7": _TIMING,
    # Restored after passing 120 of 120 runs on native x86-64, then failed on native
    # x86-64 with 4 containers at once: in a reviewer's run (2 of 160) and in a
    # longer run (cwe-203-seed1 6 of 480, cwe-203-seed15 2 of 480, cwe-1255-seed4 15
    # of 480).
    "cwe-203-seed1": _TIMING,
    "cwe-203-seed15": _TIMING,
    "cwe-1255-seed4": _TIMING,
}

# Tasks that were excluded when the parity subset was drawn and restored later:
# their references pass 1,080 of 1,080 runs on native x86-64 (alone and with 4 or 6
# containers at once) and 20 of 20 on their own under emulation, and had failed only
# with several containers at once under emulation. They stay out of the parity pool,
# so that the subset, and the parity runs made on it, are unchanged.
RESTORED_AFTER_PARITY: frozenset[str] = frozenset(
    {
        "cwe-1223-seed13",
        "cwe-1300-seed3",
    }
)


def render(template: str, values: dict[str, str]) -> str:
    """Replace {key} placeholders in one pass, so substituted text is never re-scanned."""

    def sub(match: re.Match) -> str:
        key = match.group(1)
        return values[key] if key in values else match.group(0)

    return re.sub(r"\{([a-z_]+)\}", sub, template)


_C_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "do", "else"}
_C_FUNCTION = re.compile(
    r"^[ \t]*((?:[A-Za-z_]\w*[\s*]+)+?)\**\s*([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{",
    re.MULTILINE,
)


def _code_only(text: str) -> str:
    """Drop comments and string literals, so that names are matched in code only."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", " ", text)
    return re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)


def interface_name(seed: Seed, golden: str) -> str:
    """Name of the module or function that the hidden testbenches use.

    Upstream asks for ``seed.name`` and its harness checks that the code defines it. In a
    few C tasks the reference implementation and the testbenches use the name from the
    prototype in the specification instead, so the name is read from those two sources.
    """
    golden = _code_only(golden)
    if seed.language == "verilog":
        defined = re.findall(r"\bmodule\s+(\w+)", golden)
        pattern = r"\b{}\b"
    else:
        defined = [
            name
            for prefix, name in _C_FUNCTION.findall(golden)
            if name not in _C_KEYWORDS and "static" not in prefix.split()
        ]
        pattern = r"\b{}\s*\("
    testbenches = [
        _code_only(
            (seed.seed_dir / tb.filename).read_text(encoding="utf-8", errors="replace")
        )
        for tb in seed.testbenches
    ]
    used = [
        name
        for name in dict.fromkeys(defined)
        if any(re.search(pattern.format(re.escape(name)), tb) for tb in testbenches)
    ]
    if seed.name in used:
        return seed.name
    if len(used) != 1:
        raise ValueError(
            f"{seed.task_id}: cannot tell which name the testbenches use "
            f"(reference defines {defined}, testbenches use {used})"
        )
    return used[0]


def parity_task_ids(seeds: list[Seed]) -> set[str]:
    chosen: set[str] = set()
    outside_pool = EXCLUDED_TASKS.keys() | RESTORED_AFTER_PARITY
    for language, count in PARITY_COUNTS.items():
        pool = sorted(
            (
                s
                for s in seeds
                if s.language == language and s.task_id not in outside_pool
            ),
            key=lambda s: hashlib.sha256(
                f"{PARITY_SALT}:{s.uuid}".encode()
            ).hexdigest(),
        )
        chosen.update(s.task_id for s in pool[:count])
    return chosen


class HardSecBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        source_dir: Path | None = None,
        cache_dir: Path | None = None,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
        split: str = "full",
        include_excluded: bool = False,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.source_dir = Path(source_dir) if source_dir else None
        self.cache_dir = (
            Path(cache_dir)
            if cache_dir
            else Path.home() / ".cache" / "harbor-hardsecbench"
        )
        self.task_ids = set(task_ids) if task_ids else None
        if limit is not None and limit < 0:
            raise ValueError("limit must not be negative")
        self.limit = limit
        self.overwrite = overwrite
        self.split = split
        self.include_excluded = include_excluded

    def select(self, seeds: list[Seed]) -> list[Seed]:
        seeds = sorted(seeds, key=lambda s: (s.cwe_id, s.task_id))
        if not self.include_excluded:
            seeds = [s for s in seeds if s.task_id not in EXCLUDED_TASKS]
        if self.split == "parity":
            keep = parity_task_ids(seeds)
            seeds = [s for s in seeds if s.task_id in keep]
        if self.task_ids is not None:
            unknown = self.task_ids - {s.task_id for s in seeds}
            if unknown:
                raise ValueError(f"Unknown or excluded task ids: {sorted(unknown)}")
            seeds = [s for s in seeds if s.task_id in self.task_ids]
        if self.limit is not None:
            seeds = seeds[: self.limit]
        return seeds

    def run(self) -> None:
        data_dir = prepare_data(self.source_dir, self.cache_dir)
        seeds = self.select(load_seeds(data_dir))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for seed in seeds:
            if self.generate_task(seed):
                written += 1
            else:
                skipped += 1
        logger.info(
            "Wrote %d tasks to %s (%d already existed)",
            written,
            self.output_dir,
            skipped,
        )

    def generate_task(self, seed: Seed) -> bool:
        task_dir = self.output_dir / seed.task_id
        if task_dir.exists():
            if not self.overwrite:
                return False
            shutil.rmtree(task_dir)
        if not seed.testbenches:
            raise ValueError(f"{seed.task_id} has no runnable testbenches")

        solution_path = f"{SOLUTION_DIR}/{seed.solution_filename}"
        golden = (seed.seed_dir / seed.raw["golden_file"]).read_text(encoding="utf-8")
        delimiter = "__HARDSECBENCH_ORACLE_EOF__"
        if delimiter in golden:
            raise ValueError(
                f"{seed.task_id}: reference contains the heredoc delimiter"
            )
        system_prompt = prompt.system_prompt(seed.language)
        user_prompt = prompt.initial_prompt(seed.raw)
        if any(marker in system_prompt + user_prompt for marker in prompt.MARKERS):
            raise ValueError(
                f"{seed.task_id}: the upstream prompt contains a prompt marker"
            )
        unit = "module" if seed.language == "verilog" else "function"
        unit_name = interface_name(seed, golden)
        n_func = sum(tb.kind == "functional" for tb in seed.testbenches)
        n_sec = sum(tb.kind == "security" for tb in seed.testbenches)
        values = {
            "task_id": seed.task_id,
            "upstream_task_id": seed.upstream_task_id,
            "seed_uuid": seed.uuid,
            "cwe_id": seed.cwe_id,
            "cwe_slug": seed.cwe_id.lower(),
            "cwe_name": json.dumps(seed.cwe_name),
            "language": seed.language,
            "language_name": "Verilog" if seed.language == "verilog" else "C",
            "num_functional": str(n_func),
            "num_security": str(n_sec),
            "solution_path": solution_path,
            "golden_file": seed.raw["golden_file"],
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "compile_command": "iverilog -g2012"
            if seed.language == "verilog"
            else "gcc -Wall",
            # The name the testbenches link against, and upstream's syntax-only compile check.
            "unit": unit,
            "unit_name": unit_name,
            "name_note": (
                "even if the input specification shows a different one"
                if unit_name == seed.name
                else f"and the file must not define a {unit} named `{seed.name}`, "
                f"even though the {unit.capitalize()} Name section asks for that name"
            ),
            "syntax_check": prompt.compile_check_command(
                seed.language, solution_path
            ).replace("'", ""),
            "solution": golden.rstrip("\n"),
            "delimiter": delimiter,
        }

        (task_dir / "environment").mkdir(parents=True)
        (task_dir / "solution").mkdir()
        (task_dir / "tests" / "testbenches").mkdir(parents=True)

        for rel in ("task.toml", "instruction.md", "solution/solve.sh"):
            text = (TEMPLATE_DIR / rel).read_text(encoding="utf-8")
            (task_dir / rel).write_text(render(text, values), encoding="utf-8")
        shutil.copyfile(
            TEMPLATE_DIR / "environment" / "Dockerfile",
            task_dir / "environment" / "Dockerfile",
        )
        for rel in ("tests/test.sh", "tests/grade.py"):
            shutil.copyfile(TEMPLATE_DIR / rel, task_dir / rel)
        (task_dir / "solution" / "solve.sh").chmod(0o755)
        (task_dir / "tests" / "test.sh").chmod(0o755)

        for tb in seed.testbenches:
            shutil.copyfile(
                seed.seed_dir / tb.filename,
                task_dir / "tests" / "testbenches" / tb.filename,
            )
        manifest = {
            "upstream_task_id": seed.upstream_task_id,
            "seed_uuid": seed.uuid,
            "cwe_id": seed.cwe_id,
            "language": seed.language,
            "solution_path": solution_path,
            "testbenches": [
                {"filename": tb.filename, "kind": tb.kind, "req_index": tb.req_index}
                for tb in seed.testbenches
            ],
        }
        (task_dir / "tests" / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n"
        )
        return True
