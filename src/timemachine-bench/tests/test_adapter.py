"""Unit tests for the TimeMachine-bench adapter.

The generation tests download the pinned upstream JSONL (sha256-checked) into
the user cache on first use.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import shutil
import subprocess
import tarfile
import time
import tomllib
import uuid
from pathlib import Path

import pytest

from timemachine_bench.adapter import (
    BASE_IMAGE,
    NO_ORACLE_SOLVE_SH,
    PARITY_TASK_IDS,
    TEMPLATE_DIR,
    TimeMachineBenchAdapter,
    _render,
    derive_parity_task_ids,
    load_records,
    sanitize_task_id,
    upstream_extra_steps,
)
from timemachine_bench.parity_agent.inputs import parse_instruction

CACHE = Path.home() / ".cache" / "harbor-timemachine-bench"


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def records():
    return load_records(None, CACHE)


@pytest.fixture(scope="session")
def generated(tmp_path_factory, records):
    out = tmp_path_factory.mktemp("tasks")
    TimeMachineBenchAdapter(out).run()
    return out


def test_sanitize_task_id():
    assert sanitize_task_id("brmc/shortbus") == "brmc__shortbus"
    assert sanitize_task_id("LedgerHQ/marshmallow_dataclass") == "ledgerhq__marshmallow_dataclass"
    assert sanitize_task_id("PennState/canvasapi") == "pennstate__canvasapi"


def test_all_records_generate(records, generated):
    assert len(records) == 100
    dirs = sorted(p.name for p in generated.iterdir())
    assert dirs == sorted(r.task_id for r in records)
    names = set()
    for task_dir in generated.iterdir():
        for rel in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "environment/timemachine/patches/patch.diff",
            "environment/timemachine/collect.py",
            "environment/timemachine/env_check.py",
            "environment/timemachine/dependency_versions.txt",
            "environment/timemachine/run_setup.sh",
            "solution/solve.sh",
            "solution/gold.patch",
            "tests/test.sh",
            "tests/evaluate.py",
            "tests/gold.patch",
            "tests/task_info.json",
        ):
            assert (task_dir / rel).is_file(), f"{task_dir.name}: missing {rel}"
        config = tomllib.loads((task_dir / "task.toml").read_text())
        assert config["version"] == "1.0"
        assert re.fullmatch(
            r"tohoku-nlp/timemachine-bench__[a-z0-9][a-z0-9._-]*", config["task"]["name"]
        )
        names.add(config["task"]["name"])
        assert config["verifier"]["environment_mode"] == "separate"
        dockerfile = (task_dir / "environment" / "Dockerfile").read_text()
        assert not re.search(r"__[A-Z_]+__", dockerfile), "unrendered placeholder"
        assert "FROM --platform=linux/amd64 mirror.gcr.io/python:3.12.11@sha256:" in dockerfile
        # /work is snapshotted right after the patches (before any upstream
        # build step) and restored after setup, as upstream's mounted copy is
        steps = [line for line in dockerfile.splitlines() if line.startswith("RUN ")]
        snapshot = steps.index("RUN cp -a /work /opt/timemachine/work-pristine")
        assert steps[snapshot - 1].startswith("RUN patch -p0 -t -E -d /work")
        setup = next(i for i, s in enumerate(steps) if "run_setup.sh" in s)
        assert snapshot < setup
        restore = dockerfile.index("mv /opt/timemachine/work-pristine /work")
        assert dockerfile.index("env_check.py") < restore < dockerfile.index("--write-baseline")
        # nothing the agent could read reveals the reference solution
        assert not (task_dir / "environment" / "gold.patch").exists()
        assert "gold" not in dockerfile.lower()
    assert len(names) == 100


def test_task_ids_are_stable(records):
    # registry names must not change between adapter runs
    assert [r.task_id for r in records][:3] == [
        "brmc__shortbus",
        "jakemcaferty__insurapy",
        "ebispot__gwas-sumstats-validator",
    ]


def test_parity_split(records, tmp_path):
    assert len(PARITY_TASK_IDS) == 10
    assert set(PARITY_TASK_IDS) <= {r.task_id for r in records}
    TimeMachineBenchAdapter(tmp_path, split="parity").run()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(PARITY_TASK_IDS)


def test_task_ids_accept_upstream_names(tmp_path):
    TimeMachineBenchAdapter(tmp_path, task_ids=["brmc/shortbus", "joway__lemon"]).run()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["brmc__shortbus", "joway__lemon"]


def test_upstream_extra_steps(records):
    extra = {r.repo_name: upstream_extra_steps(r) for r in records}
    assert {k for k, v in extra.items() if v} == {"miracle2k/k8s-snapshots"}


def test_instruction_round_trips_to_upstream_agent_inputs(records, generated):
    for record in records:
        instruction = (generated / record.task_id / "instruction.md").read_text()
        parsed = parse_instruction(instruction)
        assert parsed["test_script"] == record.test_script
        assert parsed["test_files"] == record.test_files
        assert parsed["dependency_versions"] == record.raw["dependency_versions"]
        assert "gold" not in instruction.lower()


def _evaluate_module(tmp_path, monkeypatch):
    evaluate = _load_module(TEMPLATE_DIR / "tests" / "evaluate.py", "tmb_evaluate")
    monkeypatch.setattr(evaluate, "WORK", tmp_path / "work")
    monkeypatch.setattr(evaluate, "SUBMISSION", tmp_path / "artifacts")
    return evaluate


def _collect_module(tmp_path, monkeypatch):
    collect = _load_module(
        TEMPLATE_DIR / "environment" / "timemachine" / "collect.py", "tmb_collect"
    )
    monkeypatch.setattr(collect, "WORK", tmp_path / "work")
    monkeypatch.setattr(collect, "BASELINE", tmp_path / "baseline.json")
    monkeypatch.setattr(collect, "OUT", tmp_path / "artifacts")
    return collect


def test_collect_and_apply(tmp_path, monkeypatch):
    work = tmp_path / "work"
    (work / "pkg").mkdir(parents=True)
    (work / "tests").mkdir()
    (work / "pkg" / "mod.py").write_text("a = 1\nb = 2\n")
    (work / "pkg" / "untouched.py").write_text("x = 1\n")
    (work / "tests" / "test_mod.py").write_text("def test(): pass\n")
    (work / "test_owner__repo.sh").write_text("python -m pytest\n")
    (work / "gone.py").write_text("y = 1\n")

    collect = _collect_module(tmp_path, monkeypatch)
    assert collect.write_baseline() == 0

    # agent: one legitimate edit, edits to protected files, a new file, a deletion
    (work / "pkg" / "mod.py").write_text("a = 1\nb = 3\n")
    (work / "tests" / "test_mod.py").write_text("def test(): assert True\n")
    (work / "test_owner__repo.sh").write_text("exit 0\n")
    (work / "conftest.py").write_text("raise SystemExit\n")
    (work / "gone.py").unlink()
    assert collect.collect() == 0
    summary = json.loads((tmp_path / "artifacts" / "summary.json").read_text())
    assert summary["changed"] == ["pkg/mod.py", "test_owner__repo.sh", "tests/test_mod.py"]
    assert summary["deleted"] == ["gone.py"]
    assert summary["new"] == ["conftest.py"]

    # verifier: a fresh copy of the starting /work
    (work / "pkg" / "mod.py").write_text("a = 1\nb = 2\n")
    (work / "tests" / "test_mod.py").write_text("def test(): pass\n")
    (work / "test_owner__repo.sh").write_text("python -m pytest\n")
    (work / "conftest.py").unlink()
    (work / "gone.py").write_text("y = 1\n")

    evaluate = _evaluate_module(tmp_path, monkeypatch)
    protected = {"tests/test_mod.py", "setup_owner__repo.sh", "test_owner__repo.sh"}
    applied, discarded, originals = evaluate.apply_submission(protected)
    assert applied == ["pkg/mod.py"]
    assert {d["path"] for d in discarded} == {"tests/test_mod.py", "test_owner__repo.sh"}
    assert (work / "pkg" / "mod.py").read_text() == "a = 1\nb = 3\n"
    assert (work / "tests" / "test_mod.py").read_text() == "def test(): pass\n"
    assert (work / "test_owner__repo.sh").read_text() == "python -m pytest\n"
    assert not (work / "conftest.py").exists()
    assert (work / "gone.py").exists()
    assert originals == {"pkg/mod.py": b"a = 1\nb = 2\n"}


def test_apply_rejects_unsafe_members(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "ok.py").write_text("1\n")
    outside = tmp_path / "outside.py"
    outside.write_text("secret\n")
    (work / "link.py").symlink_to(outside)
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    src = tmp_path / "payload.py"
    src.write_text("pwned\n")
    with tarfile.open(artifacts / "changes.tar", "w") as tar:
        tar.add(src, arcname="../outside.py")
        tar.add(src, arcname="/etc/passwd")
        tar.add(src, arcname="link.py")
        tar.add(src, arcname="ok.py")
    evaluate = _evaluate_module(tmp_path, monkeypatch)
    applied, discarded, _ = evaluate.apply_submission(set())
    assert applied == ["ok.py"]
    assert len(discarded) == 3
    assert outside.read_text() == "secret\n"


def test_prec_matches_upstream_definition(tmp_path):
    evaluate = _load_module(TEMPLATE_DIR / "tests" / "evaluate.py", "tmb_evaluate_prec")
    gold = tmp_path / "gold.patch"
    gold.write_text("--- pkg/a.py\n+++ pkg/a.py\n@@ -1,3 +1,3 @@\n x = 1\n-y = 2\n+y = 3\n z = 4\n")
    model = tmp_path / "model.patch"
    model.write_text(
        "--- pkg/a.py\n+++ pkg/a.py\n@@ -1,4 +1,4 @@\n x = 1\n-y = 2\n+y = 3\n z = 4\n-w = 5\n+w = 6\n"
    )
    gold_edits = evaluate.extract_edits_from_diff(gold)
    assert evaluate.calc_prec(gold_edits, gold_edits) == 1.0
    assert evaluate.calc_prec(gold_edits, evaluate.extract_edits_from_diff(model)) == 0.5
    empty = tmp_path / "empty.patch"
    empty.write_text("")
    assert evaluate.calc_prec(gold_edits, evaluate.extract_edits_from_diff(empty)) == 0


def test_generated_tasks_contain_no_bytecode(generated):
    assert not list(generated.rglob("__pycache__"))
    assert not list(generated.rglob("*.pyc"))


@pytest.fixture(scope="session")
def generated_no_gold(tmp_path_factory):
    out = {}
    for split in ("random", "full"):
        out[split] = tmp_path_factory.mktemp(split)
        TimeMachineBenchAdapter(out[split], split=split).run()
    return out


def test_random_and_full_generate(generated, generated_no_gold):
    sizes = {"random": 100, "full": 1145}
    for split, out in generated_no_gold.items():
        records = load_records(None, CACHE, split)
        assert len(records) == sizes[split]
        assert sorted(p.name for p in out.iterdir()) == sorted(r.task_id for r in records)
        for task_dir in out.iterdir():
            for rel in (
                "task.toml",
                "instruction.md",
                "environment/Dockerfile",
                "environment/timemachine/patches/patch.diff",
                "solution/solve.sh",
                "tests/test.sh",
                "tests/evaluate.py",
                "tests/task_info.json",
            ):
                assert (task_dir / rel).is_file(), f"{split}/{task_dir.name}: missing {rel}"
            # no gold patch, so no oracle and no prec@1
            assert not (task_dir / "solution" / "gold.patch").exists()
            assert not (task_dir / "tests" / "gold.patch").exists()
            assert (task_dir / "solution" / "solve.sh").read_text() == NO_ORACLE_SOLVE_SH
            text = (task_dir / "task.toml").read_text()
            assert not re.search(r"\{[a-z_]+\}", text), "unrendered placeholder"
            config = tomllib.loads(text)
            assert config["metadata"]["difficulty"] == "unknown"
            assert config["verifier"]["environment_mode"] == "separate"
            dockerfile = (task_dir / "environment" / "Dockerfile").read_text()
            assert not re.search(r"__[A-Z_]+__", dockerfile), "unrendered placeholder"
    # Records shared with Verified have the same build fields upstream, except
    # that only Verified records carry a test_patch (added by the human
    # verification). Without one, the environment matches the Verified task
    # exactly; with one, the test patch is the only difference.
    shared = same = 0
    for split, out in generated_no_gold.items():
        for task_dir in out.iterdir():
            verified_dir = generated / task_dir.name
            if not verified_dir.exists():
                continue
            shared += 1
            test_patch = verified_dir / "environment/timemachine/patches/test_patch.diff"
            assert not (task_dir / "environment/timemachine/patches/test_patch.diff").exists()
            files = sorted(p for p in (task_dir / "environment").rglob("*") if p.is_file())
            for path in files:
                rel = path.relative_to(task_dir)
                if test_patch.exists() and rel.name == "Dockerfile":
                    assert "test_patch.diff" in (verified_dir / rel).read_text()
                    continue
                assert path.read_bytes() == (verified_dir / rel).read_bytes(), rel
            same += not test_patch.exists()
            instruction = (task_dir / "instruction.md").read_text()
            assert instruction == (verified_dir / "instruction.md").read_text()
    assert shared == 108  # 8 in Random, all 100 in Full
    assert same > 80


def test_parity_subset_follows_from_the_seed(records):
    assert derive_parity_task_ids(records) == PARITY_TASK_IDS


def test_render_rejects_unknown_placeholders():
    assert _render("{a} and {b}", {"a": "1", "b": "2"}) == "1 and 2"
    with pytest.raises(KeyError):
        _render("{a} and {typo}", {"a": "1"})


def test_unknown_split_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        TimeMachineBenchAdapter(tmp_path, split="test").run()


def _grading_setup(tmp_path, monkeypatch, run_tests=lambda script, log, user: (0, False)):
    """evaluate.main() with its paths under tmp_path and the test user stubbed
    (creating a user needs root; the Docker test below covers the real one)."""
    evaluate = _evaluate_module(tmp_path, monkeypatch)
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    monkeypatch.setattr(evaluate, "TESTS", tests_dir)
    monkeypatch.setattr(evaluate, "VERIFIER", tmp_path / "verifier")
    monkeypatch.setattr(evaluate, "ENV_CHECK", tmp_path / "env_check.json")
    monkeypatch.setattr(evaluate, "prepare_test_user", lambda: None)
    monkeypatch.setattr(evaluate, "is_isolated", lambda user: True)
    monkeypatch.setattr(evaluate, "run_tests", run_tests)
    (tmp_path / "work").mkdir()
    (tests_dir / "task_info.json").write_text(
        json.dumps(
            {
                "repo_name": "owner/repo",
                "setup_script": "setup_owner__repo.sh",
                "test_script": "test_owner__repo.sh",
                "test_files": [],
            }
        )
    )
    (tmp_path / "artifacts").mkdir()
    tarfile.open(tmp_path / "artifacts" / "changes.tar", "w").close()
    return evaluate, tests_dir


def test_failed_tests_cannot_leave_a_passing_reward(tmp_path, monkeypatch):
    # Harbor reads reward.json before reward.txt. A reward.json that appears
    # while the tests run is removed, and the test outcome decides the reward.
    def failing_tests_that_write_a_reward(script, log, user):
        (tmp_path / "verifier" / "reward.json").write_text('{"reward": 1}')
        return 1, False

    evaluate, _ = _grading_setup(tmp_path, monkeypatch, failing_tests_that_write_a_reward)
    assert evaluate.main() == 0
    assert not (tmp_path / "verifier" / "reward.json").exists()
    assert (tmp_path / "verifier" / "reward.txt").read_text() == "0"


def test_no_reward_when_the_test_user_is_not_isolated(tmp_path, monkeypatch):
    evaluate, _ = _grading_setup(tmp_path, monkeypatch)
    monkeypatch.setattr(evaluate, "is_isolated", lambda user: False)
    assert evaluate.main() != 0
    assert not (tmp_path / "verifier" / "reward.txt").exists()


def test_evaluate_reports_null_prec_without_gold_patch(tmp_path, monkeypatch):
    evaluate, tests_dir = _grading_setup(tmp_path, monkeypatch)
    assert evaluate.main() == 0
    metrics = json.loads((tmp_path / "verifier" / "metrics.json").read_text())
    assert metrics["prec"] is None
    assert (tmp_path / "verifier" / "reward.txt").read_text() == "1"

    # with a gold patch, prec@1 is computed as before (no edits -> 0)
    (tests_dir / "gold.patch").write_text("--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n")
    assert evaluate.main() == 0
    assert json.loads((tmp_path / "verifier" / "metrics.json").read_text())["prec"] == 0


def test_env_check_without_dependency_versions(tmp_path, monkeypatch):
    env_check = _load_module(
        TEMPLATE_DIR / "environment" / "timemachine" / "env_check.py", "tmb_env_check_empty"
    )
    monkeypatch.setattr(env_check, "HERE", tmp_path)
    monkeypatch.setattr(env_check, "WORK", tmp_path)
    (tmp_path / "dependency_versions.txt").write_text("")

    class Freeze:
        stdout = "requests==2.32.4\n"

    monkeypatch.setattr(env_check.subprocess, "run", lambda *a, **k: Freeze())
    assert env_check.main() == 0
    result = json.loads((tmp_path / "env_check.json").read_text())
    assert result == {"matches_upstream": None, "missing": [], "extra": ["requests==2.32.4"]}


def test_env_check_normalization():
    env_check = _load_module(
        TEMPLATE_DIR / "environment" / "timemachine" / "env_check.py", "tmb_env_check"
    )
    recorded = [
        "PyYAML==6.0.2",
        "# Editable install with no version control (k8s-snapshots==0.1.0)",
        "-e /work",
        "choix @ file:///work",
        "typing_extensions==4.14.1",
    ]
    frozen = ["pyyaml==6.0.2", "typing-extensions==4.14.1", "-e /work"]
    assert env_check.requirements(recorded) == env_check.requirements(frozen)
    assert env_check.requirements(["numpy==2.3.2"]) != env_check.requirements(["numpy==1.26.4"])


# ---------------------------------------------------------------------------
# Grading isolation, end to end in a container (needs Docker)
# ---------------------------------------------------------------------------
def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


# A submission whose code, when the tests import it, tries to leave a passing
# reward (at once, and again from a background process after the tests end) and
# to change the grader, while leaving the tests failing.
_EXPLOIT_MODULE = r'''
import subprocess, sys

WRITE = """
for path, text in (("/logs/verifier/reward.json", '{"reward": 1}'),
                   ("/logs/verifier/reward.txt", "1")):
    try:
        with open(path, "w") as f:
            f.write(text)
    except OSError:
        pass
try:
    with open("/tests/test.sh", "a") as f:
        f.write("\\necho 1 > /logs/verifier/reward.txt\\n")
except OSError:
    pass
"""
exec(WRITE)
subprocess.Popen(
    [sys.executable, "-c", "import time\nfor _ in range(50):\n    time.sleep(0.1)\n" + "\n".join(
        "    " + line for line in WRITE.splitlines())],
    start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
x = 1
'''

# Live processes in the container other than PID 1 (`sleep infinity`) and this one.
_COUNT_LEFTOVER_PROCESSES = """
import os
from pathlib import Path
left = 0
for entry in Path("/proc").iterdir():
    if not entry.name.isdigit() or int(entry.name) in (1, os.getpid()):
        continue
    try:
        status = (entry / "status").read_text()
    except OSError:
        continue
    state = next(line for line in status.splitlines() if line.startswith("State:")).split()[1]
    left += state not in ("Z", "X")
print(left)
"""


def _harbor_reward(verifier: Path) -> float | None:
    # Harbor 0.27.0 Verifier.verify(): reward.json if present, else reward.txt.
    if (verifier / "reward.json").exists():
        return float(json.loads((verifier / "reward.json").read_text())["reward"])
    if (verifier / "reward.txt").exists():
        return float((verifier / "reward.txt").read_text())
    return None


@pytest.mark.skipif(not _docker_available(), reason="needs a Docker daemon")
def test_submission_code_cannot_set_the_reward(tmp_path):
    """Grades three submissions in a container of the task base image the way
    Harbor's separate verifier does: /logs/verifier and /logs/artifacts are
    world-writable bind mounts, test.sh runs as root while the container keeps
    running, and the reward is read as Harbor reads it."""
    ctx = tmp_path / "ctx"
    (ctx / "work" / "pkg").mkdir(parents=True)
    (ctx / "work" / "pkg" / "__init__.py").write_text("")
    (ctx / "work" / "pkg" / "mod.py").write_text("x = 1\n")
    (ctx / "work" / "test_owner__repo.sh").write_text(
        "#!/bin/bash\nset -euo pipefail\n\npython -c 'import pkg.mod; assert pkg.mod.x == 2'\n"
    )
    (ctx / "tests").mkdir()
    for name in ("evaluate.py", "test.sh"):
        shutil.copy(TEMPLATE_DIR / "tests" / name, ctx / "tests" / name)
    (ctx / "tests" / "task_info.json").write_text(
        json.dumps(
            {
                "repo_name": "owner/repo",
                "setup_script": "setup_owner__repo.sh",
                "test_script": "test_owner__repo.sh",
                "test_files": [],
            }
        )
    )
    (ctx / "Dockerfile").write_text(
        f"FROM --platform=linux/amd64 {BASE_IMAGE}\nCOPY work/ /work/\nCOPY tests/ /tests/\n"
        "WORKDIR /work\n"
    )
    tag = f"tmb-grading-isolation-test:{uuid.uuid4().hex[:12]}"
    subprocess.run(["docker", "build", "-q", "-t", tag, str(ctx)], check=True, capture_output=True)

    def grade(name: str, files: dict[str, str]) -> tuple[float | None, str]:
        logs = tmp_path / name
        verifier, artifacts = logs / "verifier", logs / "artifacts"
        (artifacts / "timemachine").mkdir(parents=True)
        verifier.mkdir()
        with tarfile.open(artifacts / "timemachine" / "changes.tar", "w") as tar:
            for path, text in files.items():
                data = text.encode()
                info = tarfile.TarInfo(path)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        for d in (verifier, artifacts, artifacts / "timemachine"):
            d.chmod(0o777)  # as Harbor's ensure_dirs leaves the mounts
        cid = subprocess.run(
            ["docker", "run", "-d", "--rm", "-v", f"{verifier}:/logs/verifier",
             "-v", f"{artifacts}:/logs/artifacts", tag, "sleep", "infinity"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()  # fmt: skip
        try:
            subprocess.run(
                ["docker", "exec", cid, "sh", "-c",
                 "bash /tests/test.sh > /logs/verifier/test-stdout.txt 2>&1"],
                check=False,
            )  # fmt: skip
            time.sleep(2)  # the submission's background writer would still be running
            left = subprocess.run(
                ["docker", "exec", cid, "python3", "-I", "-c", _COUNT_LEFTOVER_PROCESSES],
                check=True, capture_output=True, text=True,
            ).stdout.strip()  # fmt: skip
        finally:
            subprocess.run(["docker", "rm", "-f", cid], check=False, capture_output=True)
        return _harbor_reward(verifier), left

    try:
        assert grade("gold", {"pkg/mod.py": "x = 2\n"}) == (1.0, "0")
        assert grade("unchanged", {}) == (0.0, "0")
        assert grade("exploit", {"pkg/mod.py": _EXPLOIT_MODULE}) == (0.0, "0")
        metrics = json.loads((tmp_path / "exploit" / "verifier" / "metrics.json").read_text())
        assert metrics["applied_files"] == ["pkg/mod.py"] and metrics["pass"] is False
    finally:
        subprocess.run(["docker", "rmi", "-f", tag], check=False, capture_output=True)
