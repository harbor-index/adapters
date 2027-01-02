"""Convert SOL-ExecBench problems into Harbor task directories."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent


CATEGORIES = ("FlashInfer-Bench", "L1", "L2", "Quant")

SNAPSHOT_FILES = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.txt",
)
FLASHINFER_REVISION = "4ee6fc905cdef5ef6b941b73ff4a220c92aec470"
FLASHINFER_SHA256 = "7158ee9b62030c8b9ee33359f4572cff9e710fe41b34910183ed01ffd1f5c8c6"

# Fixed before the standard run, based on earlier native hardware diagnostics.
STANDARD_EXCLUSIONS = {
    "L1": {26, 28},
    "L2": {25, 28},
    "Quant": {8, 9, 18, 19, 20, *range(24, 34)},
}

# Historical experiment selection, by category and local ordinal only.
HISTORICAL_EXCLUSIONS = {
    "FlashInfer-Bench": {14, 19},
    "L1": {24, 26, 43, 52, 67, 76},
    "L2": {2, 5, 12, 24, 25, 26, 28, 34, 47, 48, 53, 56, 59, 65, 69, 77},
    "Quant": {8, 9, 17, 18, 19, 20, 23, *range(24, 34)},
}

DATASET_REVISION = "63699402f003496acc3af4eb534a5304a8ac1ea9"
DATASET_SHA256 = "26367749022175dde0a3f2a60b795e513f8fd91d5410f8bca31a550a2beb4937"
SOL_EXECBENCH_GIT_COMMIT = "08f66938bcca823a4406c7b0fc6ce546d3731aa7"


@dataclass
class ProblemRecord:
    category: str
    problem_name: str
    problem_dir: Path
    definition: dict

    @property
    def problem_id(self) -> str:
        return f"{self.category}/{self.problem_name}"

    def excluded_by(self, exclusions: dict[str, set[int]]) -> bool:
        ordinal = self.problem_name.partition("_")[0]
        return ordinal.isdecimal() and int(ordinal) in exclusions.get(
            self.category, set()
        )

    @property
    def historical(self) -> bool:
        return not self.excluded_by(HISTORICAL_EXCLUSIONS)

    @property
    def harbor_task_id(self) -> str:
        category = self.category.lower().replace("_", "-")
        problem = self.problem_name.lower().replace("_", "-")
        return f"{category}-{problem}"

    @property
    def workload_path(self) -> Path:
        return self.problem_dir / "workload.jsonl"

    @property
    def reference_path(self) -> Path:
        return self.problem_dir / "reference.py"


def trace_inputs(record: ProblemRecord) -> list[Path]:
    """Return only the FlashInfer tensors declared by this problem."""
    blobs = set()
    for line in record.workload_path.read_text().splitlines():
        if not line.strip():
            continue
        for item in json.loads(line).get("inputs", {}).values():
            if item["type"] != "safetensors":
                continue
            path = Path(item["path"]).relative_to("data/flashinfer-trace")
            if (
                path.parts[:2] != ("blob", "workloads")
                or ".." in path.parts
                or path.suffix != ".safetensors"
            ):
                raise ValueError("Unexpected FlashInfer input path")
            blobs.add(path)
    return sorted(blobs)


def check_trace_inputs(root: Path, records: list[ProblemRecord]) -> None:
    """Verify the complete local cache against the pinned Hub LFS digests."""
    digest = hashlib.sha256()
    for path in sorted({p for record in records for p in trace_inputs(record)}):
        with (root / path).open("rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        digest.update(f"{sha}  {path.as_posix()}\n".encode())
    if digest.hexdigest() != FLASHINFER_SHA256:
        raise ValueError(f"FlashInfer workload files differ from {FLASHINFER_REVISION}")


class HarborTaskPaths:
    def __init__(self, task_dir: Path) -> None:
        self.task_dir = task_dir
        self.environment_dir = task_dir / "environment"
        self.solution_dir = task_dir / "solution"
        self.tests_dir = task_dir / "tests"
        self.problem_dir = self.tests_dir / "problem"

        self.task_toml = task_dir / "task.toml"
        self.instruction_md = task_dir / "instruction.md"
        self.dockerfile = self.environment_dir / "Dockerfile"
        self.environment_snapshot_dir = self.environment_dir / "sol_execbench"
        self.solve_sh = self.solution_dir / "solve.sh"
        self.test_sh = self.tests_dir / "test.sh"
        self.meta_json = self.tests_dir / "task_meta.json"

        self.task_dir.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.task_dir.mkdir(mode=0o700)
        self.environment_dir.mkdir(parents=True, exist_ok=True)
        self.solution_dir.mkdir(parents=True, exist_ok=True)
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        self.problem_dir.mkdir(parents=True, exist_ok=True)


def _read_text(path: Path) -> str:
    return path.read_text()


def _copy_public_file(source: Path, target: Path) -> None:
    """Restore the pinned non-executable Git mode inside the private task directory.

    Harbor includes modes in its Docker cache key. A wheel installer or a
    restrictive checkout can change those modes. Only use this for public
    evaluator and template files, never for dataset content.
    """
    shutil.copyfile(source, target)
    target.chmod(0o644)


def _render(template: str, **kwargs: str) -> str:
    return template.format(**kwargs)


def check_dataset(records: list[ProblemRecord]) -> None:
    """Check the full local input before filtering. Preserve both positional orders."""
    digest = hashlib.sha256()
    for record in sorted(records, key=lambda r: r.problem_id):
        d = record.definition
        if record.reference_path.read_text() != d["reference"]:
            raise ValueError(
                f"Reference differs from its definition in {record.problem_id}"
            )
        fields = [record.problem_id, d, list(d["inputs"]), list(d["outputs"])]
        digest.update(
            json.dumps(fields, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        )
        digest.update(record.workload_path.read_bytes())
    if len(records) != 235 or digest.hexdigest() != DATASET_SHA256:
        raise ValueError(
            f"Expected the complete upstream export of dataset {DATASET_REVISION}"
        )


def _format_mapping(title: str, payload: dict) -> str:
    lines = [f"## {title}", ""]
    for key, value in payload.items():
        lines.append(f"- `{key}`: {json.dumps(value, ensure_ascii=False)}")
    lines.append("")
    return "\n".join(lines)


def _tags_for_problem(category: str) -> str:
    tags = ["gpu-kernel", "sol-execbench", category.lower().replace("_", "-")]
    return ", ".join(f'"{tag}"' for tag in tags)


def _difficulty_for_category(category: str) -> str:
    if category == "L1":
        return "medium"
    if category == "L2":
        return "hard"
    if category == "Quant":
        return "hard"
    return "medium"


class SOLExecBenchAdapter:
    """Generate Harbor tasks from the SOL-ExecBench dataset."""

    def __init__(
        self,
        benchmark_dir: Path,
        output_dir: Path,
        *,
        split: str = "standard",
        include_unstable: bool | None = None,
        categories: list[str] | None = None,
        limit: int | None = None,
        template_dir: Path | None = None,
        verifier_timeout_sec: int | None = None,
        agent_timeout_sec: int = 3600,
        memory_mb: int | None = None,
        benchmark_reference: bool = False,
        flashinfer_trace_dir: Path | None = None,
    ) -> None:
        self.benchmark_dir = benchmark_dir.resolve()
        self.output_dir = output_dir.resolve()
        if limit is not None and limit < 1:
            raise ValueError("Task limit must be positive")
        if verifier_timeout_sec is not None and verifier_timeout_sec < 2:
            raise ValueError("Verifier timeout must allow at least two seconds")
        if agent_timeout_sec < 1:
            raise ValueError("Agent timeout must be positive")
        if memory_mb is not None and memory_mb < 1:
            raise ValueError("Host memory must be positive")
        self.flashinfer_trace_dir = flashinfer_trace_dir
        self.memory_mb = memory_mb
        if include_unstable is not None:
            if split != "standard":
                raise ValueError("Choose split or the legacy include_unstable option")
            split = "full" if include_unstable else "historical"
        if split not in {"standard", "full", "historical"}:
            raise ValueError(f"Unknown task split: {split}")
        self.split = split
        self.categories = categories or list(CATEGORIES)
        self.limit = limit
        self.template_dir = (
            template_dir or Path(__file__).parent / "task-template"
        ).resolve()
        self.verifier_timeout_sec = verifier_timeout_sec
        self.agent_timeout_sec = agent_timeout_sec
        self.benchmark_reference = benchmark_reference

        self.t_task_toml = self.template_dir / "task.toml"
        self.t_instruction = self.template_dir / "instruction.md"
        self.t_dockerfile = self.template_dir / "environment" / "Dockerfile"
        self.t_docker_compose = (
            self.template_dir / "environment" / "docker-compose.yaml"
        )
        self.t_solve = self.template_dir / "solution" / "solve.sh"
        self.t_test = self.template_dir / "tests" / "test.sh"
        self.repo_root = self.benchmark_dir.parent.parent
        self.source_files = self._validate_checkout()

    def _validate_checkout(self) -> list[str]:
        required = (*SNAPSHOT_FILES, "src/sol_execbench")
        if (
            self.benchmark_dir != self.repo_root / "data/benchmark"
            or not self.benchmark_dir.is_dir()
            or not (self.repo_root / ".git").exists()
            or any(not (self.repo_root / path).exists() for path in required)
        ):
            raise ValueError(
                "Expected data/benchmark inside a complete SOL-ExecBench Git checkout"
            )

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args], cwd=self.repo_root, text=True
            ).strip()

        revision = git("rev-parse", "HEAD")
        if revision != SOL_EXECBENCH_GIT_COMMIT:
            raise ValueError(
                f"Expected SOL-ExecBench {SOL_EXECBENCH_GIT_COMMIT}, found {revision}"
            )
        if git(
            "status", "--porcelain", "--untracked-files=all", "--", *required, "src"
        ):
            raise ValueError(
                "The upstream files bundled in the image must be unmodified"
            )

        # Include only tracked sources, even when the checkout has ignored local data.
        return git("ls-files", "-z", "--", "src").rstrip("\0").split("\0")

    def _selected(self, record: ProblemRecord) -> bool:
        if record.category not in self.categories:
            return False
        if self.split == "historical":
            return record.historical
        return self.split == "full" or not record.excluded_by(STANDARD_EXCLUSIONS)

    def discover(self, *, full: bool = False) -> list[ProblemRecord]:
        records: list[ProblemRecord] = []
        for category in CATEGORIES if full else self.categories:
            category_dir = self.benchmark_dir / category
            if not category_dir.is_dir():
                continue
            for problem_dir in sorted(category_dir.iterdir()):
                definition_path = problem_dir / "definition.json"
                workload_path = problem_dir / "workload.jsonl"
                if not definition_path.exists() or not workload_path.exists():
                    continue
                definition = json.loads(definition_path.read_text())
                records.append(
                    ProblemRecord(
                        category=category,
                        problem_name=problem_dir.name,
                        problem_dir=problem_dir,
                        definition=definition,
                    )
                )
        return records if full else [r for r in records if self._selected(r)]

    def run(
        self, task_ids: list[str] | None = None, *, overwrite: bool = False
    ) -> None:
        if task_ids is not None and not task_ids:
            raise ValueError("An explicit task selection cannot be empty")
        records = self.discover(full=True)
        check_dataset(records)
        if self.flashinfer_trace_dir is not None:
            check_trace_inputs(self.flashinfer_trace_dir, records)
        records = [r for r in records if self._selected(r)]
        if task_ids:
            requested = set(task_ids)
            records = [
                r
                for r in records
                if r.problem_id in requested or r.harbor_task_id in requested
            ]
            missing = requested.difference(r.problem_id for r in records).difference(
                r.harbor_task_id for r in records
            )
            if missing:
                raise ValueError(
                    f"Unknown or excluded task IDs: {', '.join(sorted(missing))}. "
                    "Use --split full to include all hardware requirements."
                )
            if len(records) != len(task_ids):
                raise ValueError("A task was requested more than once")
        if self.limit is not None:
            records = records[: self.limit]
        if not records:
            raise ValueError(
                "No tasks selected. Check the benchmark directory and filters."
            )
        selected = {r.harbor_task_id for r in records}
        if any(
            p.parent.name not in selected for p in self.output_dir.glob("*/task.toml")
        ):
            raise ValueError(
                "Use a fresh output directory to avoid mixing task selections"
            )
        success, failures = self.generate_many(records, overwrite=overwrite)
        print(f"Generated {len(success)} tasks in {self.output_dir}")
        if failures:
            raise RuntimeError(f"Failed to generate {len(failures)} tasks")

    def generate_task(self, record: ProblemRecord, *, overwrite: bool = False) -> Path:
        task_dir = self.output_dir / record.harbor_task_id
        if task_dir.exists():
            if not overwrite:
                raise FileExistsError(f"Target already exists: {task_dir}")
            shutil.rmtree(task_dir)

        paths = HarborTaskPaths(task_dir)

        description = dedent(record.definition.get("description", "")).strip()
        axes = record.definition.get("axes", {})
        inputs = record.definition.get("inputs", {})
        outputs = record.definition.get("outputs", {})
        custom_entrypoint = record.definition.get("custom_inputs_entrypoint") or "none"

        instruction = _render(
            _read_text(self.t_instruction),
            problem_id=record.problem_id,
            problem_name=record.problem_name,
            category=record.category,
            description=description or "No description provided.",
            axes_block=_format_mapping("Axes", axes),
            input_args=", ".join(inputs),
            all_args=", ".join([*inputs, *outputs]),
            output_names=", ".join(outputs),
            inputs_block=_format_mapping("Inputs", inputs),
            outputs_block=_format_mapping("Outputs", outputs),
            custom_inputs_entrypoint=custom_entrypoint,
        )
        paths.instruction_md.write_text(instruction)

        # CUPTI activity records consume host RAM. Reserve extra headroom
        # for the long-running FlashInfer prefill case.
        budget, memory_mb = 3600, 65536
        if record.category == "FlashInfer-Bench":
            budget, memory_mb = 21600, 98304
            if record.problem_name.startswith("014_"):
                budget, memory_mb = 43200, 786432
        if self.verifier_timeout_sec is not None:
            budget = self.verifier_timeout_sec
        if self.memory_mb is not None:
            memory_mb = self.memory_mb
        task_toml = _render(
            _read_text(self.t_task_toml),
            task_name=record.harbor_task_id,
            difficulty=_difficulty_for_category(record.category),
            tags=_tags_for_problem(record.category),
            memory_mb=str(memory_mb),
            verifier_timeout=str(float(budget)),
            agent_timeout=str(float(self.agent_timeout_sec)),
        )
        paths.task_toml.write_text(task_toml)

        blobs = trace_inputs(record)
        setup = ""
        if self.flashinfer_trace_dir is not None:
            for path in blobs:
                dest = paths.tests_dir / "flashinfer-trace" / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.flashinfer_trace_dir / path, dest)
        elif blobs:
            # Preserve generation without a local cache. Never fetch definitions.
            setup = "RUN " + shlex.join(
                [
                    "/venv/bin/hf",
                    "download",
                    "flashinfer-ai/flashinfer-trace",
                    *(p.as_posix() for p in blobs),
                    "--repo-type=dataset",
                    "--revision",
                    FLASHINFER_REVISION,
                    "--local-dir",
                    "/sol-execbench/data/flashinfer-trace",
                ]
            )
        dockerfile = _render(_read_text(self.t_dockerfile), flashinfer_setup=setup)
        paths.dockerfile.write_text(dockerfile)
        if self.t_docker_compose.exists():
            _copy_public_file(
                self.t_docker_compose, paths.environment_dir / "docker-compose.yaml"
            )
        self._copy_environment_snapshot(paths.environment_snapshot_dir)

        shutil.copyfile(record.reference_path, paths.solution_dir / "reference.py")
        shutil.copyfile(self.t_solve, paths.solve_sh)
        paths.solve_sh.chmod(0o755)

        paths.test_sh.write_text(_read_text(self.t_test))
        (paths.tests_dir / "bench_config.json").write_text(
            json.dumps({"benchmark_reference": self.benchmark_reference}) + "\n"
        )
        _copy_public_file(
            self.t_test.with_name("verify.py"), paths.tests_dir / "verify.py"
        )
        paths.test_sh.chmod(0o755)

        definition_file = paths.problem_dir / "definition.json"
        if record.definition.get("hf_id") == "":
            # The dataset uses an empty string for missing optional Hub IDs.
            definition = dict(record.definition)
            definition["hf_id"] = None
            definition_file.write_text(json.dumps(definition, indent=2) + "\n")
        else:
            shutil.copy2(record.problem_dir / "definition.json", definition_file)
        shutil.copy2(record.workload_path, paths.problem_dir / "workload.jsonl")

        meta = {
            "problem_id": record.problem_id,
            "problem_name": record.problem_name,
            "category": record.category,
            "definition_name": record.definition["name"],
            "hf_id": record.definition.get("hf_id") or None,
            "upstream_commit": SOL_EXECBENCH_GIT_COMMIT,
            "dataset_revision": DATASET_REVISION,
            "destination_passing_style": False,
            "inputs": list(inputs),
            # Reserve time for interpreter startup, diagnostics and reward delivery.
            "evaluation_timeout_sec": budget - min(60, max(1, budget // 10)),
            "description": description,
            "axes": record.definition.get("axes", {}),
            "outputs": list(outputs.keys()),
            "uses_custom_inputs": bool(
                record.definition.get("custom_inputs_entrypoint")
            ),
            "source_benchmark_dir": record.problem_id,
            "excluded_from_full_adapter": False,
            "stable_subset_v1": record.historical,
        }
        paths.meta_json.write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
        )

        return task_dir

    def _copy_environment_snapshot(self, target_dir: Path) -> None:
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in SNAPSHOT_FILES:
            _copy_public_file(self.repo_root / filename, target_dir / filename)
        for path in self.source_files:
            target = target_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy_public_file(self.repo_root / path, target)

    def generate_many(
        self,
        records: list[ProblemRecord] | None = None,
        *,
        overwrite: bool = False,
    ) -> tuple[list[Path], list[tuple[str, str]]]:
        success: list[Path] = []
        failures: list[tuple[str, str]] = []
        for idx, record in enumerate(
            self.discover() if records is None else records, start=1
        ):
            try:
                out = self.generate_task(record, overwrite=overwrite)
                print(f"[{idx}] OK")
                success.append(out)
            except Exception as exc:  # pragma: no cover - CLI-facing
                msg = f"{type(exc).__name__}: {exc}"
                print(f"[{idx}] FAIL {record.problem_id}: {msg}")
                failures.append((record.problem_id, msg))
        return success, failures


def default_benchmark_candidates() -> list[Path]:
    env_dir = os.environ.get("SOLEXECBENCH_BENCHMARK_DIR")
    return [Path(env_dir)] if env_dir else []


def resolve_benchmark_dir(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    for candidate in default_benchmark_candidates():
        if candidate.is_dir():
            return candidate.resolve()
    raise FileNotFoundError(
        "SOL-ExecBench benchmark directory not found. Pass --benchmark-dir explicitly or set SOLEXECBENCH_BENCHMARK_DIR."
    )


def stable_subset_size() -> int:
    root = resolve_benchmark_dir()
    return sum(
        ProblemRecord(category, p.name, p, {}).historical
        for category in CATEGORIES
        for p in (root / category).glob("*")
        if (p / "definition.json").is_file()
    )
