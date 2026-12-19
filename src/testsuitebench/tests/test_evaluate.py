"""Unit tests for the verifier's port of TestSuiteBench scoring."""

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

EVALUATE = Path(__file__).resolve().parents[1] / "src" / "testsuitebench" / "task-template" / "tests" / "evaluate.py"
spec = importlib.util.spec_from_file_location("tsb_evaluate", EVALUATE)
ev = importlib.util.module_from_spec(spec)
sys.modules["tsb_evaluate"] = ev
spec.loader.exec_module(ev)


def br(binary_id, role, statuses, error=None):
    return ev.BinaryResult(
        binary_id=binary_id,
        role=role,
        test_results=[ev.TestResult(n, s) for n, s in statuses.items()],
        error_code=error,
    )


def test_parse_results_statuses_and_reruns():
    xml = """<testsuites><testsuite name="s">
      <testcase classname="eval.test_a" name="test_pass"/>
      <testcase classname="eval.test_a" name="test_fail"><failure message="x"/></testcase>
      <testcase classname="eval.test_a" name="test_err"><error message="y"/></testcase>
      <testcase classname="eval.test_a" name="test_skip"><skipped/></testcase>
      <testcase classname="eval.test_a" name="test_flaky"><rerunFailure message="1st"/></testcase>
      <testcase classname="eval.test_a" name="test_flaky"/>
      <testcase classname="" name="bare"/>
    </testsuite></testsuites>"""
    got = {t.name: t.status for t in ev.parse_results(xml)}
    assert got == {
        "eval.test_a.test_pass": "passed",
        "eval.test_a.test_fail": "failure",
        "eval.test_a.test_err": "error",
        "eval.test_a.test_skip": "skipped",
        "eval.test_a.test_flaky": "passed",
        "bare": "passed",
    }


def test_parse_results_single_testsuite_root_and_invalid_chars():
    # junitparser 5.x (what upstream's junitparser>=3 resolves to) reads a bare
    # <testsuite> root; 3.x returned no tests for it.
    xml = '<testsuite name="s"><testcase classname="c" name="t\x01"/></testsuite>'
    assert [t.name for t in ev.parse_results(xml)] == ["c.t?"]


def test_parse_results_empty_raises():
    with pytest.raises(ev.StepError):
        ev.parse_results("   ")


def test_score_kills_flaky_and_errors():
    gt = [
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "failure"}),
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),
    ]
    mutants = [
        br("m1", "candidate", {"a": "failure", "b": "passed", "c": "passed", "flaky": "passed"}),  # killed by a
        br("m2", "candidate", {"a": "passed", "b": "passed", "c": "passed", "flaky": "failure"}),  # flaky only: survives
        br("m3", "candidate", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),  # survives
        br("m4", "candidate", {}, error="run_tests_timeout"),  # errored: not a kill
        br("m5", "candidate", {"a": "passed", "c": "passed", "flaky": "passed"}),  # b missing: killed
    ]
    s = ev.score(gt, mutants)
    assert s["n_mutants"] == 5
    assert s["killed_mutants"] == ["m1", "m5"]
    assert s["mutation_score"] == pytest.approx(2 / 5)
    assert s["n_flaky_tests"] == 1
    assert s["n_valid_tests"] == 2
    assert s["validity_rate"] == pytest.approx(2 / 4)


def test_score_ignores_unusable_reference_trials():
    gt = [
        br("ground_truth", "ground_truth", {}, error="run_tests_timeout"),
        br("ground_truth", "ground_truth", {"a": "passed"}),
    ]
    s = ev.score(gt, [br("m1", "candidate", {"a": "failure"})])
    assert s["validity_rate"] == 1.0
    assert s["mutation_score"] == 1.0


def test_score_subtest_parent_status():
    gt = [br("ground_truth", "ground_truth", {"t (sub1)": "passed", "t": "passed"})]
    # The mutant reports only the parent test, which failed: subtests inherit it.
    s = ev.score(gt, [br("m1", "candidate", {"t": "failure"})])
    assert s["killed_mutants"] == ["m1"]


def test_score_no_valid_tests_is_zero():
    gt = [br("ground_truth", "ground_truth", {"a": "failure"})]
    s = ev.score(gt, [br("m1", "candidate", {"a": "failure"})])
    assert s["mutation_score"] == 0.0
    assert s["validity_rate"] == 0.0


def test_filter_ignored_uses_function_name():
    res = br("x", "ground_truth", {"b1/eval.t.test_x[param-1]": "failure", "b1/eval.t.test_y": "passed"})
    ev.filter_ignored(res, {ev.test_function_name("b1/eval.t.test_x")})
    assert [t.name for t in res.test_results] == ["b1/eval.t.test_y"]


def test_restore_symlinks_from_manifest(tmp_path):
    import json
    import os

    eval_dir = tmp_path / "eval"
    (eval_dir / "fixtures").mkdir(parents=True)
    (eval_dir / ev.SYMLINK_MANIFEST).write_text(json.dumps([
        {"path": "fixtures/abs", "target": "/nonexistent"},
        {"path": "fixtures/rel", "target": "../../../../etc/bashrc"},
        {"path": "../escape", "target": "/x"},
        {"path": "/abs/escape", "target": "/x"},
    ]))
    assert ev.restore_symlinks(eval_dir) == 2
    assert os.readlink(eval_dir / "fixtures" / "abs") == "/nonexistent"
    assert os.readlink(eval_dir / "fixtures" / "rel") == "../../../../etc/bashrc"
    assert not (tmp_path / "escape").is_symlink()
    assert ev.restore_symlinks(tmp_path / "missing") == 0


def test_reference_trials_round_trip():
    gt = [
        br("ground_truth", "ground_truth", {"a": "passed", "b": "failure"}),
        br("ground_truth", "ground_truth", {"a": "passed"}, error="run_tests_timeout"),
    ]
    gt[0].seconds = 12.5
    loaded = ev.load_trials(ev.dump_trials(gt))
    assert loaded == gt
    mutant = [br("m1", "candidate", {"a": "failure", "b": "failure"})]
    assert ev.score(loaded, mutant) == ev.score(gt, mutant)


def test_vault_round_trip_and_checksum(tmp_path):
    import gzip
    import hashlib

    vault = ev.Vault(tmp_path / "vault")
    (tmp_path / "ref").write_bytes(b"reference")
    vault.add_file("reference", tmp_path / "ref")
    blob = tmp_path / "m.gz"
    blob.write_bytes(gzip.compress(b"mutant"))
    vault.add_gzip("m1", blob, hashlib.sha256(b"mutant").hexdigest())
    with pytest.raises(ev.ChecksumError):
        vault.add_gzip("m2", blob, hashlib.sha256(b"other").hexdigest())
    vault.add_gzip("m3", blob, hashlib.sha256(b"mutant").hexdigest())
    assert list((tmp_path / "vault").iterdir()) == []  # nothing on disk names the vault
    assert "m2" not in vault.index
    for key, expected in (("m3", b"mutant"), ("reference", b"reference"), ("m1", b"mutant")):
        out = tmp_path / f"{key}.bin"
        vault.extract(key, out)
        assert out.read_bytes() == expected
        assert out.stat().st_mode & 0o111


def test_fetch_assets_fails_closed_on_damaged_payload(tmp_path, monkeypatch):
    import gzip
    import hashlib
    import json

    baked = tmp_path / "baked"
    (baked / "mutants" / ".artifacts").mkdir(parents=True)
    (baked / "executable").write_bytes(b"reference")
    (baked / "support_resolved").touch()
    manifest = {"mutants": [
        {"id": "repo_1", "artifact": {"compression": "gzip", "path": ".artifacts/a.gz",
                                      "sha256": hashlib.sha256(b"expected").hexdigest()}},
        {"id": "repo_2"},  # no payload in the manifest: an errored mutant, as upstream
    ]}
    (baked / "mutants" / "mutants.json").write_text(json.dumps(manifest))
    (baked / "mutants" / ".artifacts" / "a.gz").write_bytes(gzip.compress(b"different"))
    monkeypatch.setattr(ev, "BAKED", baked)
    monkeypatch.setattr(ev, "ASSETS", tmp_path / "assets")
    monkeypatch.setattr(ev, "SUPPORT_DIR", tmp_path / "support")
    meta = {"instance_id": "x", "hf": {"mutants_repo": "r", "mutants_revision": "v"}}
    with pytest.raises(ev.ChecksumError):
        ev.fetch_assets(meta, ev.Vault(tmp_path / "v1"))

    (baked / "mutants" / ".artifacts" / "a.gz").write_bytes(gzip.compress(b"expected"))
    vault = ev.Vault(tmp_path / "v2")
    gt, mutants, _ = ev.fetch_assets(meta, vault)
    assert [(m.id, m.key is not None) for m in mutants] == [("repo_1", True), ("repo_2", False)]
    vault.extract(gt, tmp_path / "gt")
    vault.extract(mutants[0].key, tmp_path / "m")
    assert (tmp_path / "gt").read_bytes() == b"reference"
    assert (tmp_path / "m").read_bytes() == b"expected"


def test_fs_guard_cleans_new_entries_and_rejects_changes(tmp_path):
    import time

    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "conf").write_text("a")
    (root / "etc" / "gone").write_text("a")
    (root / "skip").mkdir()
    guard = ev.FsGuard(str(root), {str(root / "skip")})
    etc_mtime = (root / "etc").stat().st_mtime_ns
    time.sleep(0.02)

    (root / "etc" / "note").write_text("left for a later run")
    (root / "new" / "deep").mkdir(parents=True)
    (root / "new" / "deep" / "f").write_text("x")
    (root / "new-sibling").write_text("x")
    (root / "skip" / "kept").write_text("x")
    guard.restore()
    assert sorted(p.name for p in root.iterdir()) == ["etc", "skip"]
    assert sorted(p.name for p in (root / "etc").iterdir()) == ["conf", "gone"]
    assert (root / "etc").stat().st_mtime_ns == etc_mtime  # no trace of the deleted note
    assert (root / "skip" / "kept").exists()  # skipped paths are left to the caller

    time.sleep(0.02)
    (root / "etc" / "conf").write_text("b")  # cannot be undone
    with pytest.raises(ev.IsolationViolation, match="modified .*conf"):
        guard.restore()
    (root / "etc" / "gone").unlink()
    with pytest.raises(ev.IsolationViolation, match="deleted .*gone"):
        guard.restore()


def test_fs_guard_puts_back_backed_up_files_and_allows_lock_files(tmp_path):
    import os
    import time

    root = tmp_path / "root"
    var, cargo, usr = root / "var", root / "cargo", root / "usr"
    for d in (var / "lib" / "state", cargo / "registry", usr):
        d.mkdir(parents=True)
    (var / "lib" / "state" / "db").write_text("original")
    (var / "lib" / "state" / "link").symlink_to("db")
    (var / "lock").write_text("")
    (cargo / ".global-cache").write_text("sqlite")
    (cargo / "registry" / "index").write_text("big")  # below the top level: not backed up
    (usr / "lock").write_text("")
    (usr / "data").write_text("x")
    db_mtime = (var / "lib" / "state" / "db").stat().st_mtime_ns
    state_mtime = (var / "lib" / "state").stat().st_mtime_ns
    guard = ev.FsGuard(str(root), vault=ev.Vault(tmp_path / "vault"),
                       backup_trees=(str(var),), backup_dirs=(str(cargo),))
    time.sleep(0.02)

    (var / "lib" / "state" / "db").write_text("note for a later run")
    (cargo / ".global-cache").write_text("updated")
    (var / "lock").write_text("")  # truncated again: ctime moves, still empty
    os.utime(usr / "lock")
    guard.restore()
    assert (var / "lib" / "state" / "db").read_text() == "original"
    assert (var / "lib" / "state" / "db").stat().st_mtime_ns == db_mtime
    assert (cargo / ".global-cache").read_text() == "sqlite"

    shutil.rmtree(var / "lib")  # `rm -rf` of a whole backed-up tree
    guard.restore()
    assert (var / "lib" / "state" / "db").read_text() == "original"
    assert os.readlink(var / "lib" / "state" / "link") == "db"
    assert (var / "lib" / "state").stat().st_mtime_ns == state_mtime

    (usr / "lock").write_text("not empty any more")
    with pytest.raises(ev.IsolationViolation, match="modified .*usr/lock"):
        guard.restore()
    (usr / "lock").write_text("")
    (cargo / "registry" / "index").write_text("changed")
    with pytest.raises(ev.IsolationViolation, match="modified .*registry/index"):
        guard.restore()


def test_isolation_violation_is_not_an_infrastructure_error():
    # A suite-caused change scores 0; only the grader's own failures record no reward.
    assert not issubclass(ev.IsolationViolation, ev.InfraError)
    assert issubclass(ev.IsolationError, ev.InfraError)


def test_prefetch_stages_support_executables_bundled_at_generation(monkeypatch, tmp_path):
    tests_dir, baked = tmp_path / "tests", tmp_path / "baked"
    (tests_dir / "assets" / "support").mkdir(parents=True)
    (tests_dir / "assets" / "support" / "helper").write_bytes(b"\x7fELF helper")
    monkeypatch.setattr(ev, "TESTS_DIR", tests_dir)
    monkeypatch.setattr(ev, "BAKED", baked)
    monkeypatch.setattr(ev, "ASSETS", tmp_path / "assets")
    monkeypatch.setattr(ev, "SUPPORT_DIR", tmp_path / "support")

    def fake_download(url, dest, **_):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text('{"mutants": []}' if dest.name == "mutants.json" else "reference")
        return dest

    monkeypatch.setattr(ev, "download", fake_download)
    meta = {"instance_id": "x", "support_executables_resolved": True,
            "hf": {k: "v" for k in ("reference_impl_repo", "reference_impl_revision",
                                    "mutants_repo", "mutants_revision")}}
    ev.prefetch(meta)
    _, _, support = ev.fetch_assets(meta, ev.Vault(tmp_path / "vault"))
    assert [p.name for p in support] == ["helper"]
    assert support[0].read_bytes() == b"\x7fELF helper"


def test_held_output_hides_grader_output_until_release(tmp_path):
    import os
    import subprocess

    script = f"""
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("ev", {str(EVALUATE)!r})
ev = importlib.util.module_from_spec(spec); sys.modules["ev"] = ev; spec.loader.exec_module(ev)
held = ev.HeldOutput(ev.Path({str(tmp_path / "state")!r}))
print("running mutant 1/3", flush=True)
size = os.path.getsize({str(tmp_path / "out.txt")!r})
held.release()
print("visible size during grading:", size)
"""
    with open(tmp_path / "out.txt", "wb") as out:
        subprocess.run([sys.executable, "-c", script], stdout=out, stderr=subprocess.STDOUT, check=True)
    text = (tmp_path / "out.txt").read_text()
    assert "visible size during grading: 0" in text
    assert text.index("running mutant 1/3") < text.index("visible size")
    assert os.listdir(tmp_path / "state") == []  # the buffer has no name


def test_infrastructure_errors_propagate_but_suite_errors_score(monkeypatch, tmp_path):
    runner = object.__new__(ev.Runner)
    runner.run_timeout = 5

    def broken(binary):
        raise OSError("No space left on device")

    monkeypatch.setattr(runner, "prepare_workspace", broken, raising=False)
    with pytest.raises(ev.InfraError):
        runner.run("ground_truth", "ground_truth", tmp_path / "executable")

    def no_run_sh(binary):
        raise ev.StepError("check_run_sh_failed", "eval/run.sh does not exist")

    monkeypatch.setattr(runner, "prepare_workspace", no_run_sh, raising=False)
    result = runner.run("ground_truth", "ground_truth", tmp_path / "executable")
    assert result.error_code == "check_run_sh_failed"
