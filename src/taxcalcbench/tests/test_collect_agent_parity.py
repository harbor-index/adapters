"""Tests for parity/collect_agent_parity.py (CLI-agent runs on both sides)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "parity" / "collect_agent_parity.py"
spec = importlib.util.spec_from_file_location("collect_agent_parity", SCRIPT)
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)

CASES = ["ty25-ca-001", "ty24-a"]


def _score(strict: bool, by_line: float, found: bool = True) -> dict:
    return {
        "strictly_correct_return": strict,
        "lenient_correct_return": strict,
        "correct_by_line_score": by_line,
        "lenient_correct_by_line_score": by_line,
        "output_found": found,
        "output_too_large": False,
    }


def _trial(job: Path, case: str, n: int, score: dict | None, exception: str | None = None,
           started: str = "2026-01-01T00:00:00Z", ran: bool = True, agent: str = "codex",
           message: str = "Command failed (exit 1): codex exec --json -- -", collected: str = "ok",
           environment: str = "daytona", kwargs: dict | None = None, multiplier: float | None = None,
           extra_hosts: list[str] | None = None, agent_multiplier: float | None = None) -> None:
    trial = job / f"{case}__{n}"
    (trial / "verifier").mkdir(parents=True)
    (trial / "artifacts").mkdir()
    (trial / "artifacts" / "manifest.json").write_text(json.dumps(
        [{"source": "/logs/artifacts", "status": "ok"}, {"source": "/app/output", "status": collected}]))
    (job / "config.json").write_text(json.dumps({
        "agents": [{"name": agent, "kwargs": {"version": "0.171.0", **(kwargs or {"reasoning_effort": "high"})},
                    "extra_allowed_hosts": extra_hosts or []}],
        "environment": {"type": environment}, "timeout_multiplier": 1.0,
        "agent_setup_timeout_multiplier": multiplier, "agent_timeout_multiplier": agent_multiplier}))
    reward = None
    if score is not None:
        (trial / "verifier" / "score.json").write_text(json.dumps(score))
        reward = 1 if score["strictly_correct_return"] and score["output_found"] else 0
    (trial / "result.json").write_text(json.dumps({
        "task_name": f"column-tax/taxcalcbench__{case}",
        "started_at": started,
        "agent_info": {"name": agent, "version": "0.171.0", "model_info": {"name": "gpt-6-luna", "provider": "openai"}},
        "agent_execution": {"started_at": started} if ran else None,
        "exception_info": {"exception_type": exception, "exception_message": message} if exception else None,
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
    }))


def _original(run: Path, rows: list[tuple[str, bool, dict | None, bool]], network: str = "model-host-only") -> None:
    run.mkdir(parents=True)
    records = []
    for case, scored, score, found in rows:
        record = {"case_id": case, "scored": scored, "outcome": "ok" if scored else "api_failure",
                  "failure": None if scored else "ApiOverloadedError", "answer_found": found}
        if score:
            record.update({k: v for k, v in score.items() if k.endswith("return") or k.endswith("score")})
        records.append(record)
    (run / "results.json").write_text(json.dumps({
        "agent": "codex@0.171.0", "model": "gpt-6-luna", "environment": "daytona", "network": network,
        "settings": {"reasoning_effort": "high", "web_search": "disabled"}, "records": records}))


def test_harbor_run_uses_each_cases_first_counted_trial(tmp_path):
    job, retry = tmp_path / "run1", tmp_path / "run1-retry"
    _trial(job, "ty25-ca-001", 1, _score(True, 1.0))
    _trial(job, "ty24-a", 1, _score(True, 1.0), exception="ApiOverloadedError")  # API failure: not counted
    _trial(retry, "ty24-a", 2, _score(False, 0.5), started="2026-01-02T00:00:00Z")
    run = cap.harbor_run([job, retry])
    assert run["scored"]["ty24-a"]["by_line"] == 50.0
    assert run["not_counted"] == ["ty24-a: ApiOverloadedError"]
    assert cap.run_metrics(run, CASES) == {"strict": 50.0, "by_line": 75.0, "lenient_strict": 50.0, "lenient_by_line": 75.0}


@pytest.mark.parametrize("exception,counted", [
    ("AgentTimeoutError", True),
    ("NonZeroAgentExitCodeError", True),
    ("ContextWindowExceededError", True),
    ("AgentSafetyRefusalError", True),
    ("RuntimeError", False),            # sandbox failure
    ("DaytonaError", False),            # a type the harness has no rule for
    ("AgentAuthenticationError", False),
    ("VerifierTimeoutError", False),
])
def test_which_harbor_failures_count(tmp_path, exception, counted):
    _trial(tmp_path / "job", "ty24-a", 1, _score(False, 0.25), exception=exception)
    run = cap.harbor_run([tmp_path / "job"])
    assert ("ty24-a" in run["scored"]) is counted


def test_missing_answer_counts_as_an_empty_answer_on_both_sides(tmp_path):
    _trial(tmp_path / "job", "ty24-a", 1, _score(False, 0.4, found=False))
    harbor = cap.harbor_run([tmp_path / "job"])
    assert harbor["scored"]["ty24-a"]["by_line"] == 40.0 and harbor["no_answer"] == ["ty24-a"]
    _original(tmp_path / "orig", [("ty24-a", True, _score(False, 0.4), False)])
    original = cap.original_run(tmp_path / "orig")
    assert original["scored"]["ty24-a"]["by_line"] == 40.0 and original["no_answer"] == ["ty24-a"]


def test_trials_without_an_agent_run_or_a_score_do_not_count(tmp_path):
    _trial(tmp_path / "job", "ty24-a", 1, _score(False, 0.4), ran=False)
    _trial(tmp_path / "job", "ty25-ca-001", 1, None)
    assert cap.harbor_run([tmp_path / "job"])["scored"] == {}


def test_harbor_trials_that_failed_around_the_agent_do_not_count(tmp_path):
    # the answer folder could not be collected: the scorer saw no file, but that is not the agent's doing
    _trial(tmp_path / "a", "ty24-a", 1, _score(False, 0.4, found=False), collected="failed")
    assert cap.harbor_run([tmp_path / "a"])["not_counted"] == ["ty24-a: the answer folder was not collected from the sandbox"]
    # a command before the launch failed
    _trial(tmp_path / "b", "ty24-a", 1, _score(False, 0.4, found=False), exception="NonZeroAgentExitCodeError",
           message="Command failed (exit 1): mkdir -p /tmp/codex-secrets")
    assert cap.harbor_run([tmp_path / "b"])["scored"] == {}
    # the launch itself failed: a result of the agent
    _trial(tmp_path / "c", "ty24-a", 1, _score(False, 0.4, found=False), exception="NonZeroAgentExitCodeError",
           message="Command failed (exit 1): export PATH=x; { rm -f f; claude --verbose --output-format=stream-json --print; }")
    assert "ty24-a" in cap.harbor_run([tmp_path / "c"])["scored"]


def test_incomplete_run_has_no_metrics(tmp_path):
    _original(tmp_path / "orig", [("ty25-ca-001", True, _score(True, 1.0), True), ("ty24-a", False, None, False)])
    run = cap.original_run(tmp_path / "orig")
    assert cap.run_metrics(run, CASES) is None and len(run["not_counted"]) == 1


def test_a_longer_install_limit_is_allowed(tmp_path):
    _trial(tmp_path / "job", "ty24-a", 1, _score(True, 1.0), multiplier=5.0)
    assert cap.harbor_run([tmp_path / "job"])["timeout_multipliers"] == {}


def test_mean_sem_and_overlap():
    mean, sem = cap.mean_sem([30.0, 32.0, 34.0])
    assert mean == 32.0 and sem == pytest.approx(1.1547, abs=1e-4)
    assert cap.mean_sem([5.0]) == (5.0, None)
    assert cap.ranges_overlap([30, 34], [34, 36]) and not cap.ranges_overlap([30, 33], [34, 36])


def test_cli_reports_overlap_and_writes_the_metrics_block(tmp_path):
    cases = tmp_path / "cases.txt"
    cases.write_text("# id year name\nty25-ca-001 ty25 x\nty24-a ty24 a\n")
    args = [sys.executable, str(SCRIPT), "--cases", str(cases), "--json", str(tmp_path / "m.json")]
    for i, (a, b) in enumerate([(True, False), (False, False), (True, True)]):
        _original(tmp_path / f"o{i}", [("ty25-ca-001", True, _score(a, 1.0 if a else 0.5), True),
                                       ("ty24-a", True, _score(b, 1.0 if b else 0.5), True)])
        _trial(tmp_path / f"h{i}", "ty25-ca-001", 1, _score(b, 1.0 if b else 0.5))
        _trial(tmp_path / f"h{i}", "ty24-a", 1, _score(a, 1.0 if a else 0.5))
        args += ["--original", str(tmp_path / f"o{i}"), "--harbor", str(tmp_path / f"h{i}")]
    done = subprocess.run(args, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    block = json.loads((tmp_path / "m.json").read_text())
    assert [b["metric"] for b in block] == [label for _, label in cap.METRICS]
    assert block[0]["original_runs"] == [50.0, 0.0, 100.0] and block[0]["harbor_runs"] == [50.0, 0.0, 100.0]
    assert block[0]["original"] == "50.00 ± 28.8675"

    # another agent on one side is refused
    _trial(tmp_path / "other", "ty25-ca-001", 1, _score(True, 1.0), agent="claude-code")
    _trial(tmp_path / "other", "ty24-a", 1, _score(True, 1.0), agent="claude-code")
    done = subprocess.run(args + ["--harbor", str(tmp_path / "other")], capture_output=True, text=True)
    assert done.returncode == 1 and "do not share one agent and model" in done.stdout

    # other settings, another sandbox type or changed time limits on one side are refused
    for name, extra, text in [
        ("effort", {"kwargs": {"reasoning_effort": "low"}}, "do not share one sandbox type and agent settings"),
        ("docker", {"environment": "docker"}, "do not share one sandbox type and agent settings"),
        ("slow", {"agent_multiplier": 5.0}, "changed time limits"),
    ]:
        _trial(tmp_path / name, "ty25-ca-001", 1, _score(True, 1.0), **extra)
        _trial(tmp_path / name, "ty24-a", 1, _score(True, 1.0), **extra)
        (tmp_path / "m.json").unlink()
        done = subprocess.run(args + ["--harbor", str(tmp_path / name)], capture_output=True, text=True)
        assert done.returncode == 1 and text in done.stdout, done.stdout
        assert not (tmp_path / "m.json").exists()  # no metrics block from a failed comparison
        (tmp_path / "m.json").write_text("[]")

    # a setting that one Harbor run omits is a conflict on that side, also next to a run that sets another value
    _trial(tmp_path / "unset", "ty25-ca-001", 1, _score(True, 1.0), kwargs={"version": "0.171.0"})
    _trial(tmp_path / "unset", "ty24-a", 1, _score(True, 1.0), kwargs={"version": "0.171.0"})
    for extra in ([str(tmp_path / "unset")], [str(tmp_path / "effort"), str(tmp_path / "unset")]):
        (tmp_path / "m.json").unlink()
        done = subprocess.run(args + [x for job in extra for x in ("--harbor", job)], capture_output=True, text=True)
        assert done.returncode == 1 and "harbor   runs do not record the same agent settings" in done.stdout, done.stdout
        assert not (tmp_path / "m.json").exists()
        (tmp_path / "m.json").write_text("[]")

    # a fork run with an open network is refused
    _original(tmp_path / "open", [("ty25-ca-001", True, _score(True, 1.0), True),
                                  ("ty24-a", True, _score(True, 1.0), True)], network="open")
    done = subprocess.run(args + ["--original", str(tmp_path / "open")], capture_output=True, text=True)
    assert done.returncode == 1 and "not limited to the model endpoint" in done.stdout

    # a Harbor job that let the agent reach other hosts is refused
    _trial(tmp_path / "hosts", "ty25-ca-001", 1, _score(True, 1.0), extra_hosts=["www.irs.gov"])
    with pytest.raises(SystemExit, match="could also reach www.irs.gov"):
        cap.harbor_run([tmp_path / "hosts"])


def test_paired_interval():
    def run(scores):
        return {"scored": {c: {"strict": v} for c, v in scores.items()}}
    a = [run({"x": 0.0, "y": 100.0}), run({"x": 0.0, "y": 100.0})]
    b = [run({"x": 100.0, "y": 100.0}), run({"x": 0.0, "y": 100.0})]
    mean, low, high = cap.paired_interval(a, b, ["x", "y"], "strict")
    assert mean == 25.0 and round(low, 3) == round(25 - 12.706 * 25, 3) and round(high, 3) == round(25 + 12.706 * 25, 3)


RELAY_END = (
    '{"type":"error","message":"{\\"error\\":{\\"code\\":\\"invalid_encrypted_content\\"}}"}\n'
    '{"type":"turn.failed","error":{"message":"{\\"error\\":{\\"code\\":\\"invalid_encrypted_content\\"}}"}}\n'
)
OTHER_FAILURE_END = '{"type":"turn.failed","error":{"message":"stream disconnected"}}\n'


def _transcript(folder: Path, text: str) -> None:
    (folder / "agent").mkdir(parents=True, exist_ok=True)
    (folder / "agent" / "codex.txt").write_text('{"type":"turn.started"}\n' + text)


def test_relay_failure_is_not_counted_on_harbor(tmp_path):
    job, retry = tmp_path / "run2", tmp_path / "run2-relay-retry"
    _trial(job, "ty24-a", 1, _score(False, 0.4, found=False), exception="NonZeroAgentExitCodeError")
    _transcript(job / "ty24-a__1", RELAY_END)
    run = cap.harbor_run([job])
    assert run["scored"] == {} and run["not_counted"] == [f"ty24-a: {cap.RELAY_FAILURE}"]
    _trial(retry, "ty24-a", 2, _score(True, 1.0), started="2026-01-02T00:00:00Z")
    assert cap.harbor_run([job, retry])["scored"]["ty24-a"]["strict"] == 100.0


def test_other_failed_turns_still_count(tmp_path):
    _trial(tmp_path / "job", "ty24-a", 1, _score(False, 0.4, found=False), exception="NonZeroAgentExitCodeError")
    _transcript(tmp_path / "job" / "ty24-a__1", OTHER_FAILURE_END)
    assert "ty24-a" in cap.harbor_run([tmp_path / "job"])["scored"]
    # a relay error earlier in the transcript that Codex recovered from does not void the attempt
    _trial(tmp_path / "ok", "ty24-a", 1, _score(True, 1.0))
    _transcript(tmp_path / "ok" / "ty24-a__1", RELAY_END + '{"type":"turn.completed"}\n')
    assert "ty24-a" in cap.harbor_run([tmp_path / "ok"])["scored"]


def test_relay_failure_is_not_counted_on_the_original_side_and_a_retry_folder_fills_it(tmp_path):
    run, retry = tmp_path / "run2", tmp_path / "run2-relay-retry"
    _original(run, [("ty25-ca-001", True, _score(True, 1.0), True), ("ty24-a", True, _score(False, 0.4), False)])
    results = json.loads((run / "results.json").read_text())
    results["records"][1]["outcome"] = "agent_error"
    (run / "results.json").write_text(json.dumps(results))
    _transcript(run / "ty24-a", RELAY_END)
    first = cap.original_run(run)
    assert "ty24-a" not in first["scored"] and first["not_counted"] == [f"ty24-a: {cap.RELAY_FAILURE}"]
    _original(retry, [("ty24-a", True, _score(False, 0.5), True)])
    both = cap.original_run([run, retry])
    assert both["scored"]["ty24-a"]["by_line"] == 50.0 and both["name"] == "run2+run2-relay-retry"
    assert cap.run_metrics(both, CASES)["by_line"] == 75.0


def test_original_retry_folder_must_match_the_run(tmp_path):
    _original(tmp_path / "run", [("ty24-a", True, _score(False, 0.4), True)])
    _original(tmp_path / "retry", [("ty24-a", True, _score(False, 0.4), True)], network="open")
    with pytest.raises(SystemExit):
        cap.original_run([tmp_path / "run", tmp_path / "retry"])
