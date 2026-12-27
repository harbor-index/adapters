"""Adapter checks that need no network or upstream checkout."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from explicit_edit import adapter as A  # noqa: E402
from explicit_edit.adapter import ExplicitEditAdapter  # noqa: E402

TASK = {
    "id": "literal-1-crlf-plain",
    "category": "literal",
    "scale": 1,
    "scaleUnit": "replacement",
    "language": "text",
    "variant": "plain",
    "prompt": "In sample.txt replace the exact text.",
    "input": {"sample.txt": "old\r\nline\n", "untouched.txt": "keep"},
    "expected": {"sample.txt": "new\r\nline\n", "untouched.txt": "keep"},
    "fixtureSha256": "0" * 64,
}


# ---------------------------------------------------------------- parity split


def test_parity_manifest_is_frozen_and_upstream_compatible():
    selection = json.loads(A.PARITY_MANIFEST.read_text())
    assert selection["version"] == 1
    entries = selection["included"]
    ids = [e["id"] for e in entries]
    assert len(ids) == 22 and len(set(ids)) == 22
    assert len({e["family"] for e in entries}) == 21
    assert all(len(e["fixtureSha256"]) == 64 for e in entries)
    assert selection["upstreamCommit"] == A.UPSTREAM_COMMIT


def test_malformed_parity_manifest_is_a_value_error(monkeypatch, tmp_path):
    bad = tmp_path / "parity.json"
    bad.write_text(json.dumps({"version": 1, "included": [{"name": "x"}]}))
    monkeypatch.setattr(A, "PARITY_MANIFEST", bad)
    with pytest.raises(ValueError, match="Invalid parity manifest"):
        ExplicitEditAdapter._select_parity([])


def test_select_parity_rejects_changed_fixture():
    selection = json.loads(A.PARITY_MANIFEST.read_text())
    tasks = [{"id": e["id"], "fixtureSha256": e["fixtureSha256"]} for e in selection["included"]]
    assert [t["id"] for t in ExplicitEditAdapter._select_parity(tasks)] == [t["id"] for t in tasks]
    tasks[0] = {**tasks[0], "fixtureSha256": "f" * 64}
    with pytest.raises(ValueError, match="changed"):
        ExplicitEditAdapter._select_parity(tasks)


def test_unknown_split_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        ExplicitEditAdapter(tmp_path, split="nope")


# ---------------------------------------------------------------- task writing


def test_written_task_is_byte_exact_with_manifest(tmp_path):
    task_dir = ExplicitEditAdapter(tmp_path).write_task(TASK)
    assert (task_dir / "instruction.md").read_bytes() == TASK["prompt"].encode()
    assert (task_dir / "environment/workspace/sample.txt").read_bytes() == b"old\r\nline\n"
    for root in ("tests/expected", "solution/expected"):
        assert (task_dir / root / "sample.txt").read_bytes() == b"new\r\nline\n"
    manifest = json.loads((task_dir / "tests/expected_manifest.json").read_text())
    assert manifest == {k: hashlib.sha256(v.encode()).hexdigest() for k, v in TASK["expected"].items()}
    assert 'name = "explicit-edit/explicit-edit__literal-1-crlf-plain"' in (task_dir / "task.toml").read_text()


def test_interrupted_write_leaves_no_task_and_keeps_old_version(tmp_path, monkeypatch):
    adapter = ExplicitEditAdapter(tmp_path)
    real = A._write_tree
    calls = {"n": 0}

    def flaky(root, files):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        real(root, files)

    monkeypatch.setattr(A, "_write_tree", flaky)
    with pytest.raises(KeyboardInterrupt):
        adapter.write_task(TASK)
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(A, "_write_tree", real)
    task_dir = adapter.write_task(TASK)
    before = sorted(p.relative_to(task_dir).as_posix() for p in task_dir.rglob("*"))
    calls["n"] = 0
    monkeypatch.setattr(A, "_write_tree", flaky)
    with pytest.raises(KeyboardInterrupt):
        adapter.write_task(TASK)
    assert sorted(p.relative_to(task_dir).as_posix() for p in task_dir.rglob("*")) == before
    assert [p.name for p in tmp_path.iterdir()] == [TASK["id"]]


def test_write_task_creates_missing_output_dir(tmp_path):
    task_dir = ExplicitEditAdapter(tmp_path / "new" / "out").write_task(TASK)
    assert (task_dir / "task.toml").is_file()
    assert f'upstream_commit = "{A.UPSTREAM_COMMIT}"' in (task_dir / "task.toml").read_text()


def test_write_task_replaces_dangling_symlink(tmp_path):
    (tmp_path / TASK["id"]).symlink_to(tmp_path / "gone")
    task_dir = ExplicitEditAdapter(tmp_path).write_task(TASK)
    assert task_dir.is_dir() and not task_dir.is_symlink()


def test_interrupt_between_renames_restores_old_version(tmp_path, monkeypatch):
    adapter = ExplicitEditAdapter(tmp_path)
    task_dir = adapter.write_task(TASK)
    (task_dir / "sentinel").write_text("old")
    real = A.os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:  # the new dir moving into place
            raise KeyboardInterrupt
        real(src, dst)

    monkeypatch.setattr(A.os, "replace", flaky)
    with pytest.raises(KeyboardInterrupt):
        adapter.write_task(TASK)
    monkeypatch.setattr(A.os, "replace", real)
    assert (task_dir / "sentinel").read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == [TASK["id"]]


def staging_dir(root: Path, pid: int) -> Path:
    staging = root / f"{A.TMP_PREFIX}{TASK['id']}-abc"
    staging.mkdir(parents=True)
    (staging / A.STAGING_MARKER).write_text(f"{pid}\n")
    return staging


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_run_restores_task_left_aside_by_a_killed_run(tmp_path, monkeypatch):
    staging = staging_dir(tmp_path, dead_pid())
    ExplicitEditAdapter(tmp_path / "scratch").write_task(TASK)
    (tmp_path / "scratch" / TASK["id"]).rename(staging / f"{TASK['id']}{A.OLD_SUFFIX}")
    adapter = ExplicitEditAdapter(tmp_path)
    monkeypatch.setattr(adapter, "load_tasks", lambda: [TASK])
    adapter.run()  # restored, then kept because it is identical
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(["scratch", TASK["id"]])


def test_run_leaves_foreign_and_live_staging_dirs_alone(tmp_path, monkeypatch):
    foreign = tmp_path / f"{A.TMP_PREFIX}someone-else"
    foreign.mkdir()
    live = staging_dir(tmp_path, A.os.getpid())
    adapter = ExplicitEditAdapter(tmp_path)
    monkeypatch.setattr(adapter, "load_tasks", lambda: [TASK])
    adapter.run()
    assert foreign.is_dir() and live.is_dir()


def test_run_refuses_stale_existing_task_without_overwrite(tmp_path, monkeypatch):
    adapter = ExplicitEditAdapter(tmp_path)
    monkeypatch.setattr(adapter, "load_tasks", lambda: [TASK])
    adapter.run()
    adapter.run()  # identical: kept
    (tmp_path / TASK["id"] / "tests" / "verify.py").write_text("# old verifier\n")
    with pytest.raises(RuntimeError, match="--overwrite"):
        adapter.run()
    ExplicitEditAdapter(tmp_path, overwrite=True).write_task(TASK)
    adapter.run()


# ---------------------------------------------------------------- upstream pin


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def fake_upstream(tmp_path, monkeypatch):
    repo = tmp_path / "upstream"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "fixtures.ts").write_text("export {};\n")
    (repo / "package.json").write_text("{}\n")
    git(repo, "init", "-q")
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "pinned")
    monkeypatch.setattr(A, "UPSTREAM_COMMIT", git(repo, "rev-parse", "HEAD"))
    return repo


def check(repo: Path, allow: bool = False) -> None:
    ExplicitEditAdapter(repo.parent / "out", upstream_dir=repo, allow_unpinned_upstream=allow)._check_local_upstream(repo)


def test_clean_pinned_checkout_passes(fake_upstream):
    (fake_upstream / ".DS_Store").write_text("")
    (fake_upstream / "node_modules" / "pkg").mkdir(parents=True)
    (fake_upstream / "node_modules" / "pkg" / "package.json").write_text("{}")
    (fake_upstream / "docs").mkdir()
    (fake_upstream / "docs" / "package-notes.md").write_text("")
    check(fake_upstream)


def test_untracked_non_ascii_source_file_fails(fake_upstream):
    (fake_upstream / "src" / "额外 file.ts").write_text("")
    with pytest.raises(RuntimeError, match="untracked files"):
        check(fake_upstream)


def test_subdirectory_of_checkout_fails(fake_upstream):
    with pytest.raises(RuntimeError, match="repository root"):
        check(fake_upstream / "src")


def test_other_head_fails(fake_upstream):
    (fake_upstream / "README.md").write_text("x")
    git(fake_upstream, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    git(fake_upstream, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "next")
    with pytest.raises(RuntimeError, match="HEAD is"):
        check(fake_upstream)


def test_modified_tracked_file_fails(fake_upstream):
    (fake_upstream / "src" / "fixtures.ts").write_text("export const changed = 1;\n")
    with pytest.raises(RuntimeError, match="tracked files are modified"):
        check(fake_upstream)


def test_untracked_source_file_fails(fake_upstream):
    (fake_upstream / "src" / "extra.ts").write_text("")
    with pytest.raises(RuntimeError, match="untracked files"):
        check(fake_upstream)


def test_allow_unpinned_only_warns(fake_upstream, capsys):
    (fake_upstream / "src" / "fixtures.ts").write_text("export const changed = 1;\n")
    check(fake_upstream, allow=True)
    assert "WARNING" in capsys.readouterr().err
