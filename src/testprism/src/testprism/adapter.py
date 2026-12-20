"""Convert TestPrism's canonical task list into Harbor task directories."""

import hashlib
import re
import shutil
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

import tomli_w
import yaml

from .environments import TEMPLATE, render_public_environment, task_workdir
from .oracle import write_oracle
from .sources import (
    SourceLayout,
    load_canonical_keys,
    load_coverage_records,
    load_parity_keys,
    resolve_sources,
    task_key_path,
    validate_task_inputs,
)


def task_slug(key: str) -> str:
    """Return a stable registry-safe name of at most 63 characters."""
    task_key_path(key)
    readable = re.sub(r"[^a-z0-9]+", "-", f"testprism-{key.lower()}").strip("-")
    suffix = hashlib.sha256(key.encode()).hexdigest()[:12]
    return f"{readable[:50].rstrip('-')}-{suffix}"


def _resolve_ids(ids: list[str], aliases: dict[str, str]) -> set[str]:
    keys = set()
    for identifier in ids:
        if identifier not in aliases:
            raise ValueError(f"Unknown TestPrism task ID: {identifier}")
        keys.add(aliases[identifier])
    return keys


def _select_tasks(
    keys: list[str], split: str, include: list[str], exclude: list[str], limit: int | None,
) -> list[str]:
    if split not in ("full", "parity"):
        raise ValueError(f"Unknown TestPrism split: {split!r}")
    if limit is not None and limit <= 0:
        raise ValueError("--limit must be positive")

    slugs = {key: task_slug(key) for key in keys}
    if len(set(slugs.values())) != len(slugs):
        raise ValueError("TestPrism task slugs must be unique")
    aliases = {alias: key for key, slug in slugs.items() for alias in (key, slug, f"testprism/{slug}")}
    eligible = set(keys if split == "full" else load_parity_keys())
    selected = _resolve_ids(include, aliases) if include else eligible
    if outside := selected - eligible:
        raise ValueError(f"Task IDs outside the {split} split: {', '.join(sorted(outside))}")
    selected -= _resolve_ids(exclude, aliases)
    result = [key for key in keys if key in selected]
    if not result:
        raise ValueError("Task selection is empty")
    return result[:limit]


def _author_field(value: object) -> str:
    if isinstance(value, str) and value.strip().lower() not in {"unknown", "xxxx", "none", "n/a"}:
        return value.strip()
    return ""


def _write_config(destination: Path, key: str, original: dict, environment: dict) -> None:
    with (TEMPLATE / "task.toml").open("rb") as template:
        config = tomllib.load(template)
    config["task"]["name"] = f"testprism/{task_slug(key)}"
    if name := _author_field(original.get("author_name")):
        author = {"name": name}
        if email := _author_field(original.get("author_email")):
            author["email"] = email
        config["task"]["authors"].append(author)
    config["metadata"] = {"source_key": key, **{
        field: original[field] for field in ("difficulty", "category", "tags") if original.get(field) is not None
    }}
    config["artifacts"] = [str(PurePosixPath(environment["workdir"]) / "agent-tests")]
    config["agent"]["timeout_sec"] = float(original["max_agent_timeout_sec"])
    config["environment"].update(environment)
    test_timeout = float(original["max_test_timeout_sec"])
    solution_timeout = original.get("max_solution_timeout_sec")
    if solution_timeout is None:
        solution_timeout = test_timeout
    # Allow the upstream image build plus the serial baseline and candidate runs.
    config["verifier"]["timeout_sec"] = 3600.0 + 3300.0 + 13 * test_timeout + 10 * float(solution_timeout)
    (destination / "task.toml").write_text(tomli_w.dumps(config), encoding="utf-8")


def _write_task(layout: SourceLayout, key: str, destination: Path, coverage: dict[str, bytes]) -> None:
    task = layout.tasks_root / key
    panel = layout.patch_sets_root / key
    original = yaml.safe_load((task / "task.yaml").read_bytes())
    if not isinstance(original, dict):
        raise ValueError(f"{key}: expected a mapping in task.yaml")
    workdir = task_workdir(original)
    instruction = original["instruction"]
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError(f"{key}: missing task instruction")
    template = (TEMPLATE / "instruction.md").read_text(encoding="utf-8").removesuffix("\n")
    (destination / "instruction.md").write_text(
        template.replace("{{INSTRUCTION}}", instruction), encoding="utf-8",
    )
    environment = render_public_environment(task, destination / "environment", workdir)
    _write_config(destination, key, original, environment)

    tests = destination / "tests"
    shutil.copytree(
        TEMPLATE / "tests", tests, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    data = tests / "data"
    for name, source in (("tasks", task), ("patch_sets", panel)):
        shutil.copytree(source, data / name / key, symlinks=True)
    (data / "task_key").write_text(f"{key}\n", encoding="utf-8")
    (data / "workdir").write_text(f"{workdir}\n", encoding="utf-8")
    if coverage:
        (data / "coverage").mkdir()
        for filename, record in coverage.items():
            (data / "coverage" / filename).write_bytes(record)
    write_oracle(task, panel, destination / "solution", workdir)


class TestPrismAdapter:
    """Generate the full split or a selected subset in canonical order."""

    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        source_dir: Path | None = None,
        split: str = "full",
        *,
        exclude_task_ids: list[str] | None = None,
        tasks_dir: Path | None = None,
        patch_sets_dir: Path | None = None,
        task_list: Path | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids or []
        self.exclude_task_ids = exclude_task_ids or []
        self.source_dir = source_dir
        self.tasks_dir = tasks_dir
        self.patch_sets_dir = patch_sets_dir
        self.task_list = task_list
        self.split = split

    def run(self) -> list[Path]:
        keys = _select_tasks(
            load_canonical_keys(self.task_list), self.split,
            self.task_ids, self.exclude_task_ids, self.limit,
        )
        layout = resolve_sources(self.source_dir, self.tasks_dir, self.patch_sets_dir)
        coverage = load_coverage_records(layout, set(keys))
        output_root = self.output_dir.resolve()
        for key in keys:
            for root in (layout.tasks_root, layout.patch_sets_root):
                if output_root.is_relative_to((root / key).resolve()):
                    raise ValueError(f"Task output must be outside the upstream input for {key}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = []
        for key in keys:
            destination = self.output_dir / task_slug(key)
            if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
                raise FileExistsError(f"Task output is not a directory: {destination}")
            if destination.exists() and not self.overwrite:
                continue
            validate_task_inputs(layout, key)
            with tempfile.TemporaryDirectory(prefix=".testprism-", dir=self.output_dir) as scratch:
                staged = Path(scratch) / "task"
                staged.mkdir()
                _write_task(layout, key, staged, coverage[key])
                staged.chmod(0o755)
                backup = Path(scratch) / "previous"
                if destination.exists():
                    if not self.overwrite:
                        continue
                    destination.rename(backup)
                try:
                    staged.rename(destination)
                except OSError:
                    if backup.exists():
                        backup.rename(destination)
                    raise
            generated.append(destination)
        return generated
