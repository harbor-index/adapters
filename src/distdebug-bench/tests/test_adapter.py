"""Adapter tests. Unit tests run offline; set DISTDEBUG_SOURCE to an upstream
checkout (commit c3e929b) to also run the end-to-end generation tests:

    DISTDEBUG_SOURCE=/path/to/distdebug-bench uv run pytest tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from distdebug_bench.adapter import (
    CLI_FINISH,
    DistDebugBenchAdapter,
    SNAPSHOTS_FILE,
    Bug,
    _render,
)

SOURCE = os.environ.get("DISTDEBUG_SOURCE")
needs_source = pytest.mark.skipif(not SOURCE, reason="set DISTDEBUG_SOURCE to an upstream checkout")


def _bug(artifacts: list[Path] | None = None) -> Bug:
    return Bug(
        bug_id="zookeeper-1",
        system="zookeeper",
        number="1",
        report={"title": "T", "description": "  D {x}  \n", "branch": "release-1"},
        blocks=[{"file": "a/B.java", "function": "B.c", "start_line": "10", "end_line": 12}],
        bug_dir=Path("."),
        artifact_files=artifacts or [],
    )


def test_render_only_known_keys():
    assert _render("{a} {b} {}", {"a": "{b}"}) == "{b} {b} {}"


def test_build_task_text_matches_upstream_format(tmp_path):
    assert DistDebugBenchAdapter.build_task_text(_bug()) == "Title: T\n\nD {x}"
    log = tmp_path / "node1.log"
    log.write_text("x")
    text = DistDebugBenchAdapter.build_task_text(_bug([log]))
    assert text.endswith("Available artifact files:\n- node1.log\n")
    assert "`./.artifacts/`" in text


def test_oracle_diagnosis_is_schema_valid_and_int_lines():
    diag = DistDebugBenchAdapter.oracle_diagnosis(_bug())
    block = diag["buggy_blocks"][0]
    assert set(block) == {"file", "function", "start_line", "end_line", "bug_contribution", "patch"}
    assert block["start_line"] == 10 and isinstance(block["start_line"], int)
    assert set(diag) == {"buggy_blocks", "bug_cause_description"}


def test_snapshots_are_full_shas():
    bugs = json.loads(SNAPSHOTS_FILE.read_text())["bugs"]
    assert len(bugs) == 120
    assert all(len(b["commit"]) == 40 and int(b["commit"], 16) >= 0 for b in bugs.values())


@needs_source
def test_generate_lite(tmp_path):
    out = tmp_path / "out"
    written = DistDebugBenchAdapter(out, source_dir=Path(SOURCE)).run()
    assert len(written) == 34
    names = set()
    for task in written:
        cfg = tomllib.loads((task / "task.toml").read_text())
        names.add(cfg["task"]["name"])
        assert cfg["task"]["name"] == f"orderlab/distdebug-bench__{task.name}"
        assert cfg["verifier"]["environment_mode"] == "separate"
        assert cfg["artifacts"] == ["/workspace/diagnosis.json"]
        assert cfg["agent"]["network_mode"] == "allowlist"
        assert CLI_FINISH in (task / "instruction.md").read_text()
        # Labels and fix links live only in the verifier's build context.
        for path in (task / "environment").rglob("*"):
            assert path.name not in ("blocks.json", "report.json")
        assert "fix_link" not in (task / "instruction.md").read_text()
        for name in ("Dockerfile", "test.sh", "score_diagnosis.py", "bug_id.txt", "upstream_manifest.json"):
            assert (task / "tests" / name).is_file()
    assert len(names) == 34


@needs_source
def test_oracle_and_nop_scores_with_generated_verifier(tmp_path):
    """Run each task's own solve.sh output through its own tests/score_diagnosis.py."""
    out = tmp_path / "out"
    DistDebugBenchAdapter(out, source_dir=Path(SOURCE), task_ids=["zookeeper-2845", "ray-25699"]).run()
    for task in sorted(out.iterdir()):
        solve = (task / "solution" / "solve.sh").read_text()
        oracle = solve.split("<<'DISTDEBUG_ORACLE_EOF'\n", 1)[1].split("\nDISTDEBUG_ORACLE_EOF", 1)[0]
        for name, content in (("oracle", oracle), ("nop", None)):
            diag = tmp_path / f"{task.name}-{name}.json"
            if content is not None:
                diag.write_text(content)
            logs = tmp_path / f"{task.name}-{name}-logs"
            subprocess.run(
                [sys.executable, str(task / "tests" / "score_diagnosis.py"), "--benchmark", str(task / "tests"),
                 "--bug", task.name, "--diagnosis", str(diag), "--out-dir", str(logs)],
                check=True, capture_output=True,
            )
            reward = json.loads((logs / "reward.json").read_text())
            assert all(isinstance(v, (int, float)) for v in reward.values())
            if name == "oracle":
                assert reward["reward"] == 1.0 and reward["valid_diagnosis"] == 1
            else:
                assert reward["reward"] == 0.0 and reward["valid_diagnosis"] == 0


def _trial(job: Path, name: str, bug: str, started: str, reward: dict | None) -> None:
    trial = job / name
    (trial / "verifier").mkdir(parents=True)
    (trial / "result.json").write_text(
        json.dumps({"task_name": f"orderlab/distdebug-bench__{bug}", "started_at": started})
    )
    if reward is not None:
        (trial / "verifier" / "reward.json").write_text(json.dumps(reward))


def test_aggregate_valid_matches_upstream_selection(tmp_path: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from aggregate_valid import aggregate, trials

    invalid = {"reward": 0.0, "valid_diagnosis": 0, "block_coverage": 0.0}
    _trial(tmp_path, "a", "zookeeper-2845", "2026-01-01T00:00:00", invalid)
    _trial(tmp_path, "b", "zookeeper-2845", "2026-01-01T00:01:00", {"reward": 1.0, "valid_diagnosis": 1, "block_coverage": 1.0})
    _trial(tmp_path, "c", "zookeeper-2845", "2026-01-01T00:02:00", {"reward": 0.5, "valid_diagnosis": 1, "block_coverage": 0.5})
    _trial(tmp_path, "d", "etcd-17507", "2026-01-01T00:00:00", None)  # verifier never wrote a reward
    _trial(tmp_path / "_excluded", "e", "zookeeper-2845", "2025-12-31T00:00:00", {"reward": 0.0, "valid_diagnosis": 1, "block_coverage": 0.0})

    one = aggregate(trials([tmp_path]), attempts=1)
    assert one["per_bug"]["zookeeper-2845"]["block_coverage"] == 1.0  # first valid, not the invalid 0
    assert one["metrics"]["block_coverage"] == 1.0
    assert one["incomplete_bugs"] == {"etcd-17507": {"valid": 0, "trials": 1}}

    three = aggregate(trials([tmp_path]), attempts=3)
    assert three["per_bug"]["zookeeper-2845"]["block_coverage"] == 0.75
    assert three["incomplete_bugs"]["zookeeper-2845"] == {"valid": 2, "trials": 3}


def test_atif_trajectory_converts_for_upstream_leakage() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from harbor_job_to_distdebug import atif_messages

    atif = {
        "steps": [
            {"source": "system", "message": "sys"},
            {"source": "user", "message": "task"},
            {
                "source": "agent",
                "message": "look",
                "reasoning_content": "think",
                "tool_calls": [{"tool_call_id": "1", "function_name": "bash", "arguments": {"command": "curl x"}}],
                "observation": {"results": [{"source_call_id": "1", "content": "out"}]},
            },
        ],
        "subagent_trajectories": [{"steps": [{"source": "user", "message": "sub task"}, {"source": "agent", "message": "sub"}]}],
    }
    messages = atif_messages(atif)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool", "assistant"]
    call = messages[2]["tool_calls"][0]["function"]
    assert call["name"] == "bash" and json.loads(call["arguments"]) == {"command": "curl x"}
    assert messages[2]["reasoning_content"] == "think" and messages[3]["content"] == "out"


def test_export_never_inherits_files_from_an_earlier_export(tmp_path: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from harbor_job_to_distdebug import convert

    def job(name: str, with_files: bool) -> Path:
        trial = tmp_path / name / "zookeeper-2845__x"
        (trial / "agent").mkdir(parents=True)
        (trial / "result.json").write_text(
            json.dumps({"task_name": "orderlab/distdebug-bench__zookeeper-2845", "started_at": "t"})
        )
        if with_files:
            (trial / "artifacts" / "workspace").mkdir(parents=True)
            (trial / "artifacts" / "workspace" / "diagnosis.json").write_text("{}")
            (trial / "agent" / "mini-swe-agent.trajectory.json").write_text('{"messages": []}')
        return tmp_path / name

    answered, failed = job("answered", True), job("failed", False)
    out = tmp_path / "results"
    convert(answered, out, [])
    assert (out / "zookeeper-2845" / "run-01" / "diagnosis.json").exists()

    with pytest.raises(SystemExit, match="not empty"):
        convert(failed, out, [])  # same destination: rejected before writing
    assert (out / "zookeeper-2845" / "run-01" / "harbor_trial.txt").read_text().strip().endswith(
        "answered/zookeeper-2845__x"
    )

    fresh = tmp_path / "fresh"
    assert convert(failed, fresh, []) == (1, 1, ["zookeeper-2845__x"], [])
    run = fresh / "zookeeper-2845" / "run-01"
    assert not (run / "diagnosis.json").exists() and not (run / "trajectory.json").exists()


def test_trial_with_rejected_reward_is_not_a_valid_attempt(tmp_path: Path) -> None:
    """Agent hit RateLimitError (Harbor: reward_valid false) yet left a valid diagnosis.

    Upstream keeps no diagnosis for a failed agent run and retries, so the next valid
    trial is the one scored."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from aggregate_valid import aggregate, trials
    from harbor_job_to_distdebug import convert

    def trial(job: str, started: str, block: float, error: str | None) -> None:
        d = tmp_path / job / "zookeeper-2845__t"
        (d / "verifier").mkdir(parents=True)
        (d / "artifacts" / "workspace").mkdir(parents=True)
        (d / "artifacts" / "workspace" / "diagnosis.json").write_text("{}")
        result = {
            "task_name": "orderlab/distdebug-bench__zookeeper-2845",
            "started_at": started,
            "reward_valid": error is None,
            "exception_info": {"exception_type": error} if error else None,
        }
        (d / "result.json").write_text(json.dumps(result))
        reward = {"reward": block, "valid_diagnosis": 1, "block_coverage": block}
        (d / "verifier" / "reward.json").write_text(json.dumps(reward))

    trial("job1", "2026-01-01T00:00:00", 0.0, "RateLimitError")
    trial("job2", "2026-01-01T01:00:00", 1.0, None)
    jobs = [tmp_path / "job1", tmp_path / "job2"]

    summary = aggregate(trials(jobs), attempts=1)
    assert summary["metrics"]["block_coverage"] == 1.0
    assert summary["incomplete_bugs"] == {}
    assert summary["skipped_reward_invalid"] == [
        {"bug": "zookeeper-2845", "trial": "zookeeper-2845__t", "exception": "RateLimitError", "valid_diagnosis": 1}
    ]

    out = tmp_path / "results"
    for i, job in enumerate(jobs):
        convert(job, out / str(i), [])
    first, second = out / "0" / "zookeeper-2845" / "run-01", out / "1" / "zookeeper-2845" / "run-01"
    assert not (first / "diagnosis.json").exists()
    assert "RateLimitError" in json.loads((first / "session_stats.json").read_text())["failed_reason"]
    assert (second / "diagnosis.json").exists()


def _run_test_sh(task: Path, root: Path, diagnosis: str | None) -> tuple[int, Path]:
    """Run the task's own tests/test.sh with its container paths moved under `root`."""
    tests, logs, workspace = root / "tests", root / "logs" / "verifier", root / "workspace"
    script = (task / "tests" / "test.sh").read_text()
    script = script.replace("/tests", str(tests)).replace("/logs/verifier", str(logs))
    script = script.replace("/workspace/diagnosis.json", str(workspace / "diagnosis.json"))
    (root / "test.sh").write_text(script)
    workspace.mkdir(parents=True, exist_ok=True)
    if diagnosis is not None:
        (workspace / "diagnosis.json").write_text(diagnosis)
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"}
    run = subprocess.run(["bash", str(root / "test.sh")], capture_output=True, env=env, check=False)
    return run.returncode, logs


@needs_source
def test_scorer_failure_leaves_no_reward(tmp_path: Path) -> None:
    """A scorer crash is not a zero: with no reward file Harbor marks the trial's reward
    invalid. A malformed agent diagnosis is still a scored zero."""
    import shutil

    out = tmp_path / "out"
    DistDebugBenchAdapter(out, source_dir=Path(SOURCE), task_ids=["zookeeper-2845"]).run()
    task = out / "zookeeper-2845"
    solve = (task / "solution" / "solve.sh").read_text()
    oracle = solve.split("<<'DISTDEBUG_ORACLE_EOF'\n", 1)[1].split("\nDISTDEBUG_ORACLE_EOF", 1)[0]

    def setup(name: str) -> Path:
        root = tmp_path / name
        shutil.copytree(task / "tests", root / "tests")
        return root

    status, logs = _run_test_sh(task, setup("oracle"), oracle)
    assert status == 0 and json.loads((logs / "reward.json").read_text())["reward"] == 1.0

    status, logs = _run_test_sh(task, setup("malformed"), "{not json")
    reward = json.loads((logs / "reward.json").read_text())
    assert status == 0 and reward["reward"] == 0.0 and reward["valid_diagnosis"] == 0
    assert not (logs / "scorer_error.txt").exists()

    # Same correct diagnosis, damaged label file, and a reward left over from before the scorer ran.
    root = setup("damaged")
    labels = root / "tests" / "benchmark" / "bugs" / "zookeeper" / "2845" / "blocks.json"
    labels.write_text(labels.read_text()[:20])
    (root / "logs" / "verifier").mkdir(parents=True)
    (root / "logs" / "verifier" / "reward.json").write_text('{"reward": 1.0}')
    status, logs = _run_test_sh(task, root, oracle)
    assert status != 0
    assert not (logs / "reward.json").exists() and not (logs / "reward.txt").exists()
    assert "JSONDecodeError" in (logs / "scorer_error.txt").read_text()
