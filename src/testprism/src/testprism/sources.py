"""Resolve the canonical TestPrism task list and its upstream inputs."""

import json
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from huggingface_hub import snapshot_download

DATA_DIR = Path(__file__).with_name("data")
UPSTREAM_CANONICAL_LIST_PATH = DATA_DIR / "test-300.txt"
CANONICAL_LIST_PATH = DATA_DIR / "test-211.txt"
PARITY_LIST_PATH = DATA_DIR / "parity-46.txt"
TASK_REPO = "testprism-anonymous/testprism-verified-tasks"
TASK_REVISION = "ac3578d6deb120f34fd1d545dbe8429c547a8a62"
PATCH_REPO = "testprism-anonymous/testprism-patch-sets"
PATCH_REVISION = "254a4fe043dc41ac9bc60d241894cdec8756fb7f"
COVERAGE_FILES = (
    "ENTRY_COVERAGE_APPLICABILITY.jsonl",
    "GOLD_CHANGE_COVERAGE_APPLICABILITY.jsonl",
    "TEST_ENTRY_INFERENCES.jsonl",
)


@dataclass(frozen=True)
class SourceLayout:
    tasks_root: Path
    patch_sets_root: Path
    coverage_root: Path | None = None


def _relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (not path.parts or path.as_posix() != value or path.is_absolute()
            or ".." in path.parts or "\\" in value or any(ord(char) < 32 for char in value)):
        raise ValueError(f"Unsafe TestPrism path: {value!r}")
    return path


def task_key_path(key: str) -> PurePosixPath:
    path = _relative_path(key)
    if len(path.parts) != 2:
        raise ValueError(f"Expected a TestPrism source/task key: {key!r}")
    return path


def _load_keys(path: Path) -> list[str]:
    keys = [line for raw in path.read_text(encoding="utf-8").splitlines()
            if (line := raw.strip()) and not line.startswith("#")]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError(f"Expected a nonempty list of unique task keys: {path}")
    for key in keys:
        task_key_path(key)
    return keys


def load_canonical_keys(task_list: Path | None = None) -> list[str]:
    return _load_keys(task_list or CANONICAL_LIST_PATH)


def load_parity_keys() -> list[str]:
    return _load_keys(PARITY_LIST_PATH)


def _local_path(path: Path | None, env: str) -> Path | None:
    if path is None and (value := os.environ.get(env)):
        path = Path(value)
    if path is not None:
        path = path.expanduser().resolve()
        if not path.is_dir():
            raise FileNotFoundError(f"{env} directory does not exist: {path}")
    return path


def _coverage_root(path: Path) -> Path | None:
    return path if any((path / name).is_file() for name in COVERAGE_FILES) else None


def _download(repo: str, revision: str, cache_name: str) -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache").expanduser()
    return Path(snapshot_download(
        repo_id=repo, repo_type="dataset", revision=revision,
        local_dir=cache / "testprism" / cache_name,
    ))


def resolve_sources(
    source_dir: Path | None = None,
    tasks_dir: Path | None = None,
    patch_sets_dir: Path | None = None,
) -> SourceLayout:
    source = _local_path(source_dir, "TESTPRISM_SOURCE_DIR")
    tasks = _local_path(tasks_dir, "TESTPRISM_TASKS_DIR")
    patches = _local_path(patch_sets_dir, "TESTPRISM_PATCH_SETS_DIR")
    detected_tasks = coverage = None

    if source is not None:
        if (source / "tasks").is_dir():
            detected_tasks = source / "tasks"
            if (source / "coverage").is_dir():
                coverage = source / "coverage"
        else:
            verified = source / "verified_tasks" / "test"
            detected_tasks = verified if verified.is_dir() else None
            if detected_tasks is None and (
                _coverage_root(source) or any(path.is_dir() for path in source.glob("from-*"))
            ):
                detected_tasks = source
            if detected_tasks is not None:
                coverage = _coverage_root(detected_tasks)
        if patches is None and (source / "patch_sets").is_dir():
            patches = source / "patch_sets"

    if tasks is not None:
        coverage = _coverage_root(tasks) or coverage
    else:
        tasks = detected_tasks
    if tasks is None:
        tasks = _download(TASK_REPO, TASK_REVISION, "verified-tasks") / "verified_tasks/test"
        coverage = _coverage_root(tasks) or coverage
    if patches is None:
        root = _download(PATCH_REPO, PATCH_REVISION, "patch-sets")
        patches = root / "patch_sets" if (root / "patch_sets").is_dir() else root
    return SourceLayout(tasks, patches, coverage)


def validate_task_inputs(layout: SourceLayout, key: str) -> None:
    key_path = task_key_path(key)
    task = _input_directory(layout.tasks_root, key_path)
    for name in ("task.yaml", "Dockerfile", "docker-compose.yaml", "run-tests.sh"):
        _input_file(task, name, key)

    panel = _input_directory(layout.patch_sets_root, key_path)
    manifest = json.loads(_input_file(panel, "manifest.json", key).read_bytes())
    if not isinstance(manifest, dict) or (
        manifest.get("schema_version"), manifest.get("status"), manifest.get("task_key")
    ) != (3, "ready", key):
        raise ValueError(f"{key}: expected a ready schema-v3 patch panel")
    solutions = manifest.get("solutions")
    if not isinstance(solutions, list) or len(solutions) != 10:
        raise ValueError(f"{key}: expected ten patch candidates")

    labels = {}
    for candidate in solutions:
        if not isinstance(candidate, dict):
            raise ValueError(f"{key}: invalid patch candidate")
        candidate_id, label, path = (candidate.get(field) for field in ("id", "label", "path"))
        if not all(isinstance(value, str) and value for value in (candidate_id, label, path)):
            raise ValueError(f"{key}: incomplete patch candidate")
        if candidate_id in labels:
            raise ValueError(f"{key}: duplicate patch candidate {candidate_id}")
        labels[candidate_id] = label
        _input_file(panel, _relative_path(path), key)
    if (labels.get("gold") != "oracle_valid"
            or sorted(labels.values()) != ["oracle_invalid"] * 5 + ["oracle_valid"] * 5):
        raise ValueError(f"{key}: expected five valid candidates (including gold) and five invalid")


def _input_directory(root: Path, key: PurePosixPath) -> Path:
    directory = (root / key).resolve()
    if not directory.is_relative_to(root.resolve()) or not directory.is_dir():
        raise FileNotFoundError(f"{key}: missing or unsafe upstream directory {root / key}")
    return directory


def _input_file(directory: Path, relative: str | PurePosixPath, key: str) -> Path:
    path = directory / relative
    if not path.resolve().is_relative_to(directory) or not path.is_file():
        raise FileNotFoundError(f"{key}: missing or unsafe upstream file {path}")
    return path


def load_coverage_records(layout: SourceLayout, keys: set[str]) -> dict[str, dict[str, bytes]]:
    records: dict[str, dict[str, bytes]] = {key: {} for key in keys}
    if layout.coverage_root is not None:
        for name in COVERAGE_FILES:
            path = layout.coverage_root / name
            if not path.is_file():
                continue
            with path.open("rb") as stream:
                for line in stream:
                    if line.strip() and (key := json.loads(line)["task_key"]) in records:
                        if name in records[key]:
                            raise ValueError(f"{key}: duplicate coverage record in {path}")
                        records[key][name] = line
    return records
