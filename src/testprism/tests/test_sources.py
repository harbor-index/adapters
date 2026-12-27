import hashlib
import json
from pathlib import Path

import pytest

from testprism import sources


def test_task_lists():
    canonical = sources.load_canonical_keys()
    parity = sources.load_parity_keys()
    upstream = sources.load_canonical_keys(sources.UPSTREAM_CANONICAL_LIST_PATH)
    assert len(canonical) == len(set(canonical)) == 211
    assert len(parity) == len(set(parity)) == 46
    assert len(upstream) == len(set(upstream)) == 300
    parity_keys = set(parity)
    canonical_keys = set(canonical)
    assert [key for key in canonical if key in parity_keys] == parity
    assert [key for key in upstream if key in canonical_keys] == canonical
    assert hashlib.sha256(sources.CANONICAL_LIST_PATH.read_bytes()).hexdigest() == (
        "5f399303de16bfce4f05652a8e6b0697f3a6fbe9d5cde54df22564bff177ba22"
    )
    assert hashlib.sha256(sources.PARITY_LIST_PATH.read_bytes()).hexdigest() == (
        "f665a8a9b51d65ab07d6f1c1788346ea1e0a0fd7cbae2259b47b2425cbb31296"
    )
    assert hashlib.sha256(sources.UPSTREAM_CANONICAL_LIST_PATH.read_bytes()).hexdigest() == (
        "28a7137665713253cc498b969fb3cd5fe946cf82f9e8fa576b7848aa19029cab"
    )


@pytest.mark.parametrize("layout", ["snapshot", "repo", "direct", "coverage-only"])
def test_local_layouts(tmp_path, monkeypatch, layout):
    patches = tmp_path / "patch_sets"
    patches.mkdir()
    if layout == "snapshot":
        tasks, coverage = tmp_path / "tasks", tmp_path / "coverage"
    elif layout == "repo":
        tasks = tmp_path / "verified_tasks/test"
        coverage = tasks
    else:
        tasks = coverage = tmp_path
        if layout == "direct":
            (tasks / "from-example").mkdir()
    tasks.mkdir(parents=True, exist_ok=True)
    coverage.mkdir(exist_ok=True)
    if layout != "direct":
        (coverage / sources.COVERAGE_FILES[0]).touch()
    monkeypatch.setenv("TESTPRISM_SOURCE_DIR", str(tmp_path))
    assert sources.resolve_sources() == sources.SourceLayout(
        tasks, patches, None if layout == "direct" else coverage,
    )


def test_explicit_roots_override_environment_and_source(tmp_path, monkeypatch):
    source = tmp_path / "snapshot"
    tasks, patches = tmp_path / "other-tasks", tmp_path / "other-patches"
    for directory in (source / "tasks", source / "patch_sets", tasks, patches):
        directory.mkdir(parents=True)
    (tasks / sources.COVERAGE_FILES[0]).touch()
    monkeypatch.setenv("TESTPRISM_TASKS_DIR", str(source / "tasks"))
    monkeypatch.setenv("TESTPRISM_PATCH_SETS_DIR", str(source / "patch_sets"))
    assert sources.resolve_sources(source, tasks, patches) == sources.SourceLayout(tasks, patches, tasks)


@pytest.mark.parametrize("nested_patch_root", [True, False])
def test_pinned_huggingface_fallback(tmp_path, monkeypatch, nested_patch_root):
    for name in ("SOURCE_DIR", "TASKS_DIR", "PATCH_SETS_DIR"):
        monkeypatch.delenv(f"TESTPRISM_{name}", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    calls = []

    def download(*, repo_id, repo_type, revision, local_dir):
        calls.append((repo_id, repo_type, revision, local_dir))
        if repo_id == sources.PATCH_REPO and nested_patch_root:
            (local_dir / "patch_sets").mkdir(parents=True)
        return str(local_dir)

    monkeypatch.setattr(sources, "snapshot_download", download)
    layout = sources.resolve_sources()
    root = tmp_path / "testprism"
    assert layout.tasks_root == root / "verified-tasks/verified_tasks/test"
    patches = root / "patch-sets"
    assert layout.patch_sets_root == (patches / "patch_sets" if nested_patch_root else patches)
    assert layout.coverage_root is None
    assert calls == [
        (sources.TASK_REPO, "dataset", sources.TASK_REVISION, root / "verified-tasks"),
        (sources.PATCH_REPO, "dataset", sources.PATCH_REVISION, patches),
    ]


@pytest.fixture
def panel(tmp_path):
    key = "from-example/task"
    layout = sources.SourceLayout(tmp_path / "tasks", tmp_path / "patches")
    task, panel = layout.tasks_root / key, layout.patch_sets_root / key
    task.mkdir(parents=True)
    panel.mkdir(parents=True)
    for name in ("task.yaml", "Dockerfile", "docker-compose.yaml", "run-tests.sh"):
        (task / name).touch()
    solutions = [
        {"id": "gold" if i == 0 else f"candidate-{i}", "path": f"candidate-{i}.sh",
         "label": "oracle_valid" if i < 5 else "oracle_invalid"}
        for i in range(10)
    ]
    for entry in solutions:
        (panel / entry["path"]).touch()
    manifest = {"schema_version": 3, "status": "ready", "task_key": key, "solutions": solutions}
    (panel / "manifest.json").write_text(json.dumps(manifest))
    return layout, key, manifest


def test_validate_task_inputs(panel):
    layout, key, _ = panel
    sources.validate_task_inputs(layout, key)
    (layout.tasks_root / key / "Dockerfile").unlink()
    with pytest.raises(FileNotFoundError, match="Dockerfile"):
        sources.validate_task_inputs(layout, key)


def test_rejects_task_file_outside_source(panel, tmp_path):
    layout, key, _ = panel
    external = tmp_path / "outside.yaml"
    external.touch()
    task_yaml = layout.tasks_root / key / "task.yaml"
    task_yaml.unlink()
    task_yaml.symlink_to(external)
    with pytest.raises(FileNotFoundError, match="unsafe upstream file.*task.yaml"):
        sources.validate_task_inputs(layout, key)


def test_rejects_task_directory_outside_source(panel, tmp_path):
    layout, key, _ = panel
    task = layout.tasks_root / key
    external = task.rename(tmp_path / "outside")
    task.symlink_to(external, target_is_directory=True)
    with pytest.raises(FileNotFoundError, match="unsafe upstream directory"):
        sources.validate_task_inputs(layout, key)


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("schema_version", 2, "schema-v3"),
        ("status", "partial", "schema-v3"),
        ("task_key", "from-other/task", "schema-v3"),
        ("solutions", [], "ten patch candidates"),
    ],
)
def test_invalid_manifest(panel, field, value, match):
    layout, key, manifest = panel
    manifest[field] = value
    (layout.patch_sets_root / key / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=match):
        sources.validate_task_inputs(layout, key)


def test_bad_candidate_label_and_missing_file(panel):
    layout, key, manifest = panel
    panel_dir = layout.patch_sets_root / key
    (panel_dir / "candidate-0.sh").unlink()
    with pytest.raises(FileNotFoundError, match="candidate-0.sh"):
        sources.validate_task_inputs(layout, key)
    (panel_dir / "candidate-0.sh").touch()
    manifest["solutions"][0]["label"] = "oracle_invalid"
    (panel_dir / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="including gold"):
        sources.validate_task_inputs(layout, key)


@pytest.mark.parametrize("key", ["../escape", "a/../b", "/a/b", "a//b", "a/./b", "a/b/c", r"a/b\c"])
def test_rejects_unsafe_task_keys(key):
    with pytest.raises(ValueError):
        sources.task_key_path(key)


def test_coverage_extracts_original_records_and_skips_absent_files(tmp_path):
    selected, absent = "from-example/task", "from-example/absent"
    keys = {selected, absent}
    assert sources.load_coverage_records(sources.SourceLayout(Path(), Path()), keys) == {
        selected: {}, absent: {},
    }
    name = sources.COVERAGE_FILES[0]
    record = b'{"task_key": "from-example/task", "applicability": "unsupported"}\n'
    (tmp_path / name).write_bytes(record + b'{"task_key":"from-other/task"}\n')
    layout = sources.SourceLayout(Path(), Path(), tmp_path)
    assert sources.load_coverage_records(layout, keys) == {selected: {name: record}, absent: {}}
