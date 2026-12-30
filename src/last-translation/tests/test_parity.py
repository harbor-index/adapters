"""Tests for parity/collect_parity.py: fork runs vs. Harbor Codex jobs, on synthetic folders."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from last_translation.adapter import read_id_list
from last_translation.upstream import HF_REVISION, UPSTREAM_COMMIT, parse_verdict

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "parity" / "collect_parity.py"
spec = importlib.util.spec_from_file_location("ltb_collect_parity", SCRIPT)
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)

BASE = "https://api.example/v1"
JUDGE = "gemini-3.8-flash"


def _report(item: int, translation: str, replies: list, judge_model: str = JUDGE, base: str = BASE,
            commit: str = UPSTREAM_COMMIT) -> dict:
    """A score.json as tests/judge.py (Harbor) and agents/judge.py (fork) write it."""
    if translation == "":
        rules = [{"rule": f"rule {k}", "reply": None, "pass": False} for k in range(len(replies))]
    else:
        rules = [{"rule": f"rule {k}", "reply": r, "pass": parse_verdict(r), "served_model": "judge-served",
                  "rejected_status": None} for k, r in enumerate(replies)]
    passed = all(r["pass"] for r in rules)
    return {"id": item, "judge_model": judge_model, "judge_api_base": base, "upstream_commit": commit,
            "translation": translation, "rules": rules, "reward": int(passed),
            "rules_passed": sum(r["pass"] for r in rules), "rules_total": len(rules)}


# ------------------------------------------------ Codex transcripts (agent/codex.txt)
STARTED = {"type": "turn.started"}
WORKING = {"type": "item.started", "item": {"type": "command_execution"}}
DONE = {"type": "turn.completed", "usage": {}}
LIMIT = {"type": "turn.failed", "error": {"message": "Incomplete response returned, reason: max_output_tokens"}}
RELAY = {"type": "turn.failed", "error": {"message": "stream disconnected before completion: error sending request"}}
OTHER = {"type": "turn.failed", "error": {"message": "the agent's own failure, as the runner names it"}}
# What Codex leaves behind for each way an attempt ends.
ENDS = {None: (STARTED, WORKING, DONE), "AgentTimeoutError": (STARTED, WORKING),
        "NonZeroAgentExitCodeError": (STARTED, WORKING, LIMIT)}


def _transcript(folder: Path, session: str | None, *events: dict) -> None:
    (folder / "agent").mkdir(parents=True, exist_ok=True)
    started = [{"type": "thread.started", "thread_id": session}] if session else []
    lines = ["Reading prompt from stdin...", *(json.dumps(e) for e in (*started, *events))]
    (folder / "agent" / "codex.txt").write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- fork runs
def _fork(run: Path, rows: list[tuple], network: str = "model-host-only", **config) -> Path:
    """rows: (item, outcome, answer or None, judge replies); outcome 'api_failure' etc. is unscored."""
    run.mkdir(parents=True)
    records = []
    for item, outcome, answer, replies in rows:
        case_id = f"ltbv1-{item}"
        scored = outcome in ("ok", "timeout", "agent_error")
        attempt = 1 + sum(r["case_id"] == case_id for r in records)
        record = {"case_id": case_id, "item_id": item, "attempt": attempt, "outcome": outcome, "scored": scored,
                  "failure": {"ok": None, "timeout": "AgentTimeoutError",
                              "agent_error": "NonZeroAgentExitCodeError"}.get(outcome, "Something"),
                  "answer_found": answer is not None,
                  "pass": None}
        case_dir = run / case_id
        if case_dir.exists():
            case_dir.rename(run / f"{case_id}.attempt{attempt - 1}")
        case_dir.mkdir()
        if scored:
            text = (answer or "").rstrip("\n")
            report = _report(item, text, replies)
            report["pass"] = report["reward"] == 1
            report["served_models"] = ["judge-served"] if text else []
            record["pass"] = report["pass"]
            (case_dir / "score.json").write_text(json.dumps(report))
            if answer is not None:
                (case_dir / "translation.txt").write_text(answer)
            _transcript(case_dir, f"{case_dir}-{attempt}", *ENDS[record["failure"]])
        (case_dir / "record.json").write_text(json.dumps(record))
        records.append(record)
    run_config = {"agent": "codex", "version": "0.171.0", "model": "deepseek-v4.1-flash",
                  "reasoning_effort": "high", "web_search": "disabled", "judge_model": JUDGE,
                  "judge_api_base": BASE, "upstream_commit": UPSTREAM_COMMIT,
                  "data": f"zouhar/last-translation-benchmark@{HF_REVISION}/data/v1.json",
                  "data_revision": HF_REVISION, "data_sha256": "x", "environment": "docker", "network": network,
                  **config}
    (run / "run_config.json").write_text(json.dumps(run_config))
    (run / "results.json").write_text(json.dumps({**run_config, "records": records}))
    return run


# -------------------------------------------------------------- Harbor jobs
def _trial(job: Path, item: int, n: int, answer: str | None, replies: list, exception: str | None = None,
           message: str = "Command failed (exit 1): if [ -s ~/.nvm/nvm.sh ]; then . ~/.nvm/nvm.sh; fi; "
                          "CODEX_API_KEY= codex exec --json -- -",
           started: str = "2026-12-13T05:00:00Z", ran: bool = True, collected: str = "ok",
           reward: float | None | str = "auto", reward_valid: bool = True, judged: str | None = None,
           version: str = "0.171.0", model: str = "deepseek-v4.1-flash", checksum: str = "c",
           judge_model: str = JUDGE, kwargs: dict | None = None, extra_hosts: list | None = None,
           multipliers: dict | None = None, agent_extra: dict | None = None, env: str = "docker",
           score: bool = True) -> Path:
    trial = job / f"ltbv1-{item}__{n}"
    (trial / "verifier").mkdir(parents=True)
    if ran:
        _transcript(trial, str(trial), *ENDS.get(exception, (STARTED, WORKING, OTHER)))
    (trial / "artifacts" / "app" / "output").mkdir(parents=True)
    (trial / "artifacts" / "manifest.json").write_text(json.dumps(
        [{"source": "/logs/artifacts", "status": "ok"}, {"source": "/app/output", "status": collected}]))
    if answer is not None:
        (trial / "artifacts" / "app" / "output" / "translation.txt").write_text(answer)
    text = judged if judged is not None else (answer or "").rstrip("\n")
    report = _report(item, text, replies, judge_model=judge_model)
    if score:
        (trial / "verifier" / "score.json").write_text(json.dumps(report))
    if reward == "auto":
        reward = float(report["reward"]) if score else None
    (job / "config.json").write_text(json.dumps({
        "timeout_multiplier": 1.0, "agent_timeout_multiplier": None, "agent_setup_timeout_multiplier": 5.0,
        **(multipliers or {}),
        "environment": {"type": env, "extra_allowed_hosts": []},
        "agents": [{"name": "codex", "model_name": f"openai/{model}", "extra_allowed_hosts": extra_hosts or [],
                    "override_timeout_sec": None, "max_timeout_sec": None,
                    "kwargs": {"version": version, **(kwargs if kwargs is not None else {"reasoning_effort": "high"})},
                    **(agent_extra or {})}],
    }))
    (trial / "result.json").write_text(json.dumps({
        "task_name": f"last-translation-benchmark/ltbv1__{item}",
        "task_checksum": checksum,
        "started_at": started,
        "agent_info": {"name": "codex", "version": version, "model_info": {"name": model, "provider": "openai"}},
        "agent_execution": {"started_at": started} if ran else None,
        "exception_info": {"exception_type": exception, "exception_message": message} if exception else None,
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "reward_valid": reward_valid,
    }))
    return job


PASS, FAIL = ["pass"], ["fail"]


# --------------------------------------------------------------------- Harbor
def test_harbor_run_uses_each_items_first_counted_trial(tmp_path):
    job, retry = tmp_path / "run1", tmp_path / "run1-retry"
    _trial(job, 1, 1, "eins", PASS)
    _trial(job, 2, 1, "zwei", PASS, exception="ApiOverloadedError")  # API failure: not counted
    # the retry job fills item 2; it counts even though it started earlier, the run's own job comes first
    _trial(retry, 2, 2, "zwei", ["Fail."], started="2026-12-13T04:00:00Z")
    _trial(retry, 1, 2, "eins", FAIL, started="2026-12-13T04:00:00Z")  # item 1 already has a score
    run = cp.harbor_run([job, retry], [1, 2])
    assert run["scored"] == {1: True, 2: False}
    assert run["not_counted"] == ["2: ApiOverloadedError"]
    assert cp.pass_rate(run, [1, 2]) == 50.0


@pytest.mark.parametrize("exception,counted", [
    ("AgentTimeoutError", True),
    ("NonZeroAgentExitCodeError", True),
    ("ContextWindowExceededError", True),
    ("OutputTokenExceededError", True),
    ("AgentSafetyRefusalError", True),
    ("ApiRateLimitError", False),       # Harbor's error patterns: an outage, run again
    ("NetworkConnectionError", False),
    ("AgentAuthenticationError", False),
    ("RuntimeError", False),            # sandbox failure
    ("AgentSetupTimeoutError", False),  # install ran out of time
    ("VerifierTimeoutError", False),    # judge unreachable
    ("RewardFileNotFoundError", False),
])
def test_which_harbor_failures_count(tmp_path, exception, counted):
    _trial(tmp_path / "job", 1, 1, "eins", FAIL, exception=exception)
    assert (1 in cp.harbor_run([tmp_path / "job"], [1])["scored"]) is counted


def test_a_failure_before_the_launch_does_not_count(tmp_path):
    _trial(tmp_path / "a", 1, 1, None, FAIL, exception="NonZeroAgentExitCodeError",
           message="Command failed (exit 1): mkdir -p /tmp/codex-secrets /logs/agent")
    assert cp.harbor_run([tmp_path / "a"], [1])["not_counted"] == ["1: a step before the agent's launch failed"]


@pytest.mark.parametrize("answer", [None, "", "\n"])
def test_missing_or_empty_answer_is_a_fail_on_both_sides(tmp_path, answer):
    _trial(tmp_path / "job", 1, 1, answer, FAIL * 2)
    harbor = cp.harbor_run([tmp_path / "job"], [1])
    assert harbor["scored"] == {1: False} and harbor["no_answer"] == [1]
    _fork(tmp_path / "orig", [(1, "agent_error", answer, FAIL * 2)])
    original = cp.original_run(tmp_path / "orig", [1])
    assert original["scored"] == {1: False} and original["no_answer"] == [1]


@pytest.mark.parametrize("trial,why", [
    ({"ran": False}, "the agent did not run"),
    ({"collected": "failed"}, "the answer folder was not collected from the sandbox"),
    ({"score": False}, "no score from the verifier"),
    ({"reward_valid": False}, "reward marked invalid"),
    ({"reward": None}, "Harbor's reward and the score file disagree"),
    ({"reward": 1.0}, "Harbor's reward and the score file disagree"),
    ({"judged": "something else"}, "the verifier judged a different text than the collected answer file"),
])
def test_harbor_trials_that_failed_around_the_agent_do_not_count(tmp_path, trial, why):
    _trial(tmp_path / "job", 1, 1, "eins", FAIL, **trial)
    run = cp.harbor_run([tmp_path / "job"], [1])
    assert run["scored"] == {} and run["not_counted"] == [f"1: {why}"]


def test_trailing_newlines_of_the_answer_are_not_judged(tmp_path):
    _trial(tmp_path / "job", 1, 1, "eins\r\nzwei\n\n", PASS)
    assert cp.harbor_run([tmp_path / "job"], [1])["scored"] == {1: True}


def test_extra_hosts_are_refused(tmp_path):
    _trial(tmp_path / "job", 1, 1, "eins", PASS, extra_hosts=["www.deepl.com"])
    with pytest.raises(SystemExit, match="could also reach www.deepl.com"):
        cp.harbor_run([tmp_path / "job"], [1])


def test_changed_agent_time_limit_is_a_problem_and_a_longer_install_is_not(tmp_path):
    _trial(tmp_path / "a", 1, 1, "eins", PASS, multipliers={"agent_setup_timeout_multiplier": 10.0})
    assert cp.harbor_run([tmp_path / "a"], [1])["problems"] == []
    _trial(tmp_path / "b", 1, 1, "eins", PASS, multipliers={"agent_timeout_multiplier": 2.0})
    assert "changed time limits" in cp.harbor_run([tmp_path / "b"], [1])["problems"][0]
    _trial(tmp_path / "c", 1, 1, "eins", PASS, agent_extra={"override_timeout_sec": 3600})
    assert "changed time limits" in cp.harbor_run([tmp_path / "c"], [1])["problems"][0]
    _trial(tmp_path / "d", 1, 1, "eins", PASS, kwargs={"reasoning_effort": "high", "web_search": "live"})
    assert "web search" in cp.harbor_run([tmp_path / "d"], [1])["problems"][0]


def test_retry_job_with_other_settings_is_refused(tmp_path):
    _trial(tmp_path / "a", 1, 1, "eins", PASS)
    _trial(tmp_path / "b", 2, 1, "zwei", PASS, kwargs={"reasoning_effort": "low"})
    with pytest.raises(cp.DataError, match="different settings"):
        cp.harbor_run([tmp_path / "a", tmp_path / "b"], [1, 2])


# ------------------------------------------------------------ rule re-checks
@pytest.mark.parametrize("side", ["harbor", "original"])
@pytest.mark.parametrize("tamper,match", [
    (lambda r: r["rules"][0].update({"pass": True}), "not upstream's reading"),
    (lambda r: r.update({"reward": 1, "pass": True}), "item verdict disagrees|disagree"),
    (lambda r: r["rules"][0].update({"reply": "fail"}) if r["translation"] == "" else None, "empty translation"),
])
def test_rule_verdicts_are_rechecked(tmp_path, side, tamper, match):
    answer = "eins" if "empty" not in match else ""
    if side == "harbor":
        _trial(tmp_path / "job", 1, 1, answer, ["fail", "pass"])
        path = tmp_path / "job" / "ltbv1-1__1" / "verifier" / "score.json"
    else:
        _fork(tmp_path / "orig", [(1, "ok", answer, ["fail", "pass"])])
        path = tmp_path / "orig" / "ltbv1-1" / "score.json"
    report = json.loads(path.read_text())
    tamper(report)
    path.write_text(json.dumps(report))
    if side == "harbor":
        result = tmp_path / "job" / "ltbv1-1__1" / "result.json"
        data = json.loads(result.read_text())
        data["verifier_result"]["rewards"]["reward"] = float(report["reward"])
        result.write_text(json.dumps(data))
        with pytest.raises(cp.DataError, match=match):
            cp.harbor_run([tmp_path / "job"], [1])
    else:
        record = tmp_path / "orig" / "results.json"
        data = json.loads(record.read_text())
        data["records"][0]["pass"] = report.get("pass", data["records"][0]["pass"])
        record.write_text(json.dumps(data))
        with pytest.raises(cp.DataError, match=match):
            cp.original_run(tmp_path / "orig", [1])


def test_check_rules_accepts_upstreams_reading():
    rules = [{"rule": "a", "reply": "The translation fails.\nfail", "pass": False, "rejected_status": None},
             {"rule": "b", "reply": "**Pass**", "pass": True, "rejected_status": None},
             {"rule": "c", "reply": "teapot", "pass": False, "rejected_status": None},   # upstream's degenerate reply
             {"rule": "d", "reply": "teapot", "pass": False, "rejected_status": 422}]
    assert cp.check_rules("x", "t", rules, False) == ("a", "b", "c", "d")
    with pytest.raises(cp.DataError):
        cp.check_rules("x", "t", [], True)
    # a judged rule must say whether the request was rejected; a rejected one is a failed "teapot"
    with pytest.raises(cp.DataError, match="does not record"):
        cp.check_rules("x", "t", [{"rule": "a", "reply": "teapot", "pass": False}], False)
    with pytest.raises(cp.DataError, match="rejected must be a failed rule"):
        cp.check_rules("x", "t", [{"rule": "a", "reply": "fail", "pass": False, "rejected_status": 400}], False)
    with pytest.raises(cp.DataError, match="rejected must be a failed rule"):
        cp.check_rules("x", "t", [{"rule": "a", "reply": "pass", "pass": True, "rejected_status": 400}], False)


# --------------------------------------------------------------- fork runs
def test_fork_run_counts_only_scored_attempts(tmp_path):
    _fork(tmp_path / "orig", [(1, "api_failure", None, []), (1, "ok", "eins\n", PASS),
                              (2, "timeout", "zw", FAIL), (3, "sandbox_error", None, []),
                              (3, "setup_failure", None, []), (99, "ok", "x", PASS)])
    run = cp.original_run(tmp_path / "orig", [1, 2, 3])
    assert run["scored"] == {1: True, 2: False}
    assert run["not_counted"] == ["1: api_failure (Something)", "3: sandbox_error (Something)",
                                  "3: setup_failure (Something)"]
    assert run["extra"] == {99} and cp.pass_rate(run, [1, 2, 3]) is None


def test_fork_run_files_must_agree(tmp_path):
    _fork(tmp_path / "a", [(1, "ok", "eins", PASS)])
    (tmp_path / "a" / "ltbv1-1" / "translation.txt").write_text("anders")
    with pytest.raises(cp.DataError, match="not the saved answer file"):
        cp.original_run(tmp_path / "a", [1])
    _fork(tmp_path / "b", [(1, "ok", "eins", PASS)])
    data = json.loads((tmp_path / "b" / "results.json").read_text())
    data["records"].append(dict(data["records"][0], attempt=2))
    (tmp_path / "b" / "results.json").write_text(json.dumps(data))
    with pytest.raises(cp.DataError, match="two counted attempts"):
        cp.original_run(tmp_path / "b", [1])
    _fork(tmp_path / "c", [(1, "ok", "eins", PASS)])
    (tmp_path / "c" / "results.json").unlink()
    with pytest.raises(cp.DataError, match="has not finished"):
        cp.original_run(tmp_path / "c", [1])


# -------------------------------------------------------------- statistics
def test_mean_sem_overlap_and_t_quantiles():
    mean, sem = cp.mean_sem([30.0, 32.0, 34.0])
    assert mean == 32.0 and sem == pytest.approx(1.1547, abs=1e-4)
    assert cp.mean_sem([5.0]) == (5.0, None)
    assert cp.ranges_overlap([30, 34], [34, 36]) and not cp.ranges_overlap([30, 33], [34, 36])
    for df, t in [(1, 12.7062), (2, 4.3027), (5, 2.5706), (30, 2.0423), (69, 1.9949), (1000, 1.9623)]:
        assert cp.t95(df) == pytest.approx(t, abs=1e-3)


def test_paired_interval():
    def run(scored):
        return {"scored": scored}
    a = [run({1: False, 2: True}), run({1: False, 2: True})]
    b = [run({1: True, 2: True}), run({1: False, 2: True})]
    mean, low, high = cp.paired_interval(a, b, [1, 2])
    assert mean == 25.0 and low == pytest.approx(25 - 12.7062 * 25, abs=0.05)
    assert high == pytest.approx(25 + 12.7062 * 25, abs=0.05)


# ---------------------------------------------------------------------- CLI
def _cli(tmp_path, ids, original, harbor, json_out=None, extra=()):
    args = [sys.executable, str(SCRIPT), "--ids", str(ids), *extra]
    args += [x for o in original for x in ("--original", str(o))]
    args += [x for h in harbor for x in ("--harbor", h)]
    if json_out:
        args += ["--json", str(json_out)]
    return subprocess.run(args, capture_output=True, text=True)


def _sides(tmp_path, runs):
    """runs: list of (original passes, harbor passes) per run, over items 1 and 2."""
    originals, harbors = [], []
    for k, (orig, harb) in enumerate(runs):
        rows = [(i, "ok", f"t{i}", PASS if p else FAIL) for i, p in zip((1, 2), orig)]
        originals.append(_fork(tmp_path / f"o{k}", rows))
        for i, p in zip((1, 2), harb):
            _trial(tmp_path / f"h{k}", i, 1, f"t{i}", PASS if p else FAIL, checksum=f"c{i}")
        harbors.append(str(tmp_path / f"h{k}"))
    return originals, harbors


@pytest.fixture
def ids(tmp_path):
    path = tmp_path / "ids.txt"
    path.write_text("# test ids\n1\n2\n")
    return path


def test_cli_reports_overlap_and_writes_the_metrics_block(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (False, False)), ((False, False), (True, True)),
                                           ((True, True), (True, False))])
    out = tmp_path / "m.json"
    done = _cli(tmp_path, ids, originals, harbors, out)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PARITY MATCH" in done.stdout and "Per-item gap, Harbor minus original" in done.stdout
    block = json.loads(out.read_text())
    assert block == [{"benchmark_name": "Last Translation Benchmark (LTBv1-eval)", "metric": "Pass rate (%)",
                      "original": "50.00 ± 28.87", "harbor": "50.00 ± 28.87",
                      "original_runs": [50.0, 0.0, 100.0], "harbor_runs": [0.0, 100.0, 50.0]}]


def test_cli_without_overlap_writes_nothing(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((False, False), (True, True)), ((False, False), (True, False))])
    out = tmp_path / "m.json"
    out.write_text("[]")  # an earlier block must not survive a failed comparison
    done = _cli(tmp_path, ids, originals, harbors, out)
    assert done.returncode == 1 and "NO MATCH" in done.stdout and "DO NOT OVERLAP" in done.stdout
    assert not out.exists()


def test_cli_one_run_per_side_shows_numbers_but_claims_nothing(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False))])
    out = tmp_path / "m.json"
    done = _cli(tmp_path, ids, originals, harbors, out)
    assert done.returncode == 1 and "50.00 (one run)" in done.stdout and "at least 2" in done.stdout
    assert not out.exists()


@pytest.mark.parametrize("change,text", [
    ({"model": "gpt-6-luna"}, "do not share one"),
    ({"version": "0.170.0"}, "do not share one"),
    ({"reasoning_effort": "low"}, "do not share one"),
    ({"judge_model": "gpt-6-luna"}, "do not share one"),
    ({"judge_api_base": "https://other.example/v1"}, "do not share one"),
    ({"upstream_commit": "0" * 40}, "do not share one"),
    ({"data_revision": "0" * 40}, "do not share one"),
    ({"environment": "daytona"}, "do not share one"),
    ({"network": "open"}, "not limited to the model endpoint"),
])
def test_cli_refuses_runs_with_other_settings(tmp_path, ids, change, text):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    config = json.loads((originals[1] / "run_config.json").read_text())
    config.update(change)
    (originals[1] / "run_config.json").write_text(json.dumps(config))
    out = tmp_path / "m.json"
    done = _cli(tmp_path, ids, originals, harbors, out)
    assert done.returncode == 1 and text in done.stdout, done.stdout
    assert not out.exists()


def test_cli_refuses_harbor_trials_with_another_judge_or_model(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    _trial(tmp_path / "other", 1, 1, "t1", PASS, judge_model="gpt-6-luna", checksum="c1")
    _trial(tmp_path / "other", 2, 1, "t2", PASS, checksum="c2")
    done = _cli(tmp_path, ids, originals, [harbors[0], str(tmp_path / "other")])
    assert done.returncode == 1 and "do not share one" in done.stdout


def _rewrite(path: Path, change) -> None:
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_cli_refuses_a_score_file_of_another_item_or_another_upstream_commit(tmp_path, ids, side):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    score = (originals[1] / "ltbv1-2" / "score.json" if side == "original"
             else Path(harbors[1]) / "ltbv1-2__1" / "verifier" / "score.json")
    saved = score.read_text()
    _rewrite(score, lambda r: r.update(upstream_commit="0" * 40))
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json")
    assert done.returncode == 1 and "do not share one" in done.stdout and not (tmp_path / "m.json").exists()
    score.write_text(saved)
    _rewrite(score, lambda r: r.update(id=9999))
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json")
    assert done.returncode != 0 and "score.json is for item 9999, the" in done.stdout + done.stderr
    assert not (tmp_path / "m.json").exists()


def _reject(rule: dict) -> None:
    rule.update(reply="teapot", rejected_status=400,
                rejected_error={"type": "invalid_request_error", "param": "seed", "message": "Unsupported parameter",
                                "provider_name": "Google"})
    rule["pass"] = False


def _reject_all(report: dict) -> None:
    for rule in report["rules"]:
        _reject(rule)
    report.update(reward=0, rules_passed=0)
    if "pass" in report:
        report["pass"] = False


def test_cli_refuses_a_run_with_a_rejected_judge_request(tmp_path, ids):
    accept = ["--accept-judge-rejections"]
    originals, harbors = _sides(tmp_path, [((False, False), (False, False)), ((False, True), (False, True))])
    assert _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json").returncode == 0
    assert "judge_requests" not in (tmp_path / "m.json").read_text()  # nothing rejected: the block is as before
    # one rejected request in a Harbor run: listed, and the run is not accepted until someone says so
    _rewrite(Path(harbors[1]) / "ltbv1-1__1" / "verifier" / "score.json", _reject_all)
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json")
    assert "the judge endpoint rejected 1 of 2 requests" in done.stdout and "items 1" in done.stdout
    # what the endpoint said is shown, so the kind of rejection can be told
    assert ("1 x HTTP 400: type 'invalid_request_error', param 'seed', message 'Unsupported parameter', "
            "provider_name 'Google'") in done.stdout
    assert done.returncode == 1 and "the run is not accepted" in done.stdout and not (tmp_path / "m.json").exists()
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json", extra=accept)
    assert done.returncode == 0 and "counted as failed rules" in done.stdout and (tmp_path / "m.json").exists()
    block = json.loads((tmp_path / "m.json").read_text())[0]
    assert block["judge_requests_rejected"] == {"original": [0, 0], "harbor": [0, 1]}
    assert block["judge_requests"] == {"original": [2, 2], "harbor": [2, 2]}
    # the same on the fork side
    _rewrite(originals[1] / "ltbv1-1" / "score.json", _reject_all)
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 1 and done.stdout.count("the run is not accepted") == 2
    # a judge configuration that fails on both sides at once (the ranges still overlap): never accepted
    for item in (1, 2):
        _rewrite(originals[0] / f"ltbv1-{item}" / "score.json", _reject_all)
        _rewrite(Path(harbors[0]) / f"ltbv1-{item}__1" / "verifier" / "score.json", _reject_all)
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json", extra=accept)
    assert done.returncode == 1 and done.stdout.count("every judge request was rejected") == 2, done.stdout
    assert "ranges overlap" in done.stdout and not (tmp_path / "m.json").exists()


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_cli_refuses_judged_rules_without_a_rejection_record_or_a_served_model(tmp_path, ids, side):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    score = (originals[1] / "ltbv1-2" / "score.json" if side == "original"
             else Path(harbors[1]) / "ltbv1-2__1" / "verifier" / "score.json")
    saved = score.read_text()
    _rewrite(score, lambda r: r["rules"][0].pop("rejected_status"))
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode != 0 and "does not record whether the judge endpoint rejected" in done.stdout + done.stderr
    score.write_text(saved)
    _rewrite(score, lambda r: r["rules"][0].update(served_model=None))
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json")
    assert done.returncode == 1 and "the judge API named no model for items: 2" in done.stdout
    assert not (tmp_path / "m.json").exists()


def test_cli_refuses_runs_that_all_record_another_upstream_commit(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    other = "0" * 40
    for run in originals:
        _rewrite(run / "run_config.json", lambda c: c.update(upstream_commit=other))
        for item in (1, 2):
            _rewrite(run / f"ltbv1-{item}" / "score.json", lambda r: r.update(upstream_commit=other))
    for job in harbors:
        for item in (1, 2):
            _rewrite(Path(job) / f"ltbv1-{item}__1" / "verifier" / "score.json", lambda r: r.update(upstream_commit=other))
    done = _cli(tmp_path, ids, originals, harbors, tmp_path / "m.json")
    assert done.returncode == 1 and "another upstream commit than this adapter's" in done.stdout, done.stdout + done.stderr
    assert "do not share one" not in done.stdout and not (tmp_path / "m.json").exists()


def test_cli_refuses_the_same_folder_twice_and_other_rules_or_task_files(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    done = _cli(tmp_path, ids, [originals[0], originals[0]], harbors)
    assert done.returncode == 1 and "more than once" in done.stdout
    # item 2 judged on another rule text in one run
    score = originals[1] / "ltbv1-2" / "score.json"
    report = json.loads(score.read_text())
    report["rules"][0]["rule"] = "another rule"
    score.write_text(json.dumps(report))
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 1 and "judged on different rules" in done.stdout
    # Harbor ran item 1 on other task files in one run
    result = Path(harbors[1]) / "ltbv1-1__1" / "result.json"
    data = json.loads(result.read_text())
    data["task_checksum"] = "changed"
    result.write_text(json.dumps(data))
    done = _cli(tmp_path, ids, originals, harbors)
    assert "ran on different task files" in done.stdout


def test_cli_incomplete_run_lists_the_missing_items(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    (Path(harbors[1]) / "ltbv1-2__1" / "verifier" / "score.json").unlink()
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 1 and "NOT COMPLETE, without a score: 2" in done.stdout
    assert "attempt not counted: 2: no score from the verifier" in done.stdout


def test_cli_names_a_missing_or_empty_id_list(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    done = _cli(tmp_path, tmp_path / "none.txt", originals, harbors)
    assert done.returncode == 2 and "does not exist" in done.stderr and "Traceback" not in done.stderr
    (tmp_path / "empty.txt").write_text("# no ids\n")
    done = _cli(tmp_path, tmp_path / "empty.txt", originals, harbors)
    assert done.returncode == 2 and "no item ids" in done.stderr and "Traceback" not in done.stderr


def test_cli_shows_a_rejection_without_recorded_error_text(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((False, False), (False, False)), ((False, True), (False, True))])
    score = Path(harbors[1]) / "ltbv1-1__1" / "verifier" / "score.json"
    _rewrite(score, _reject_all)
    _rewrite(score, lambda r: [rule.pop("rejected_error") for rule in r["rules"]])
    done = _cli(tmp_path, ids, originals, harbors)
    assert "1 x HTTP 400: no error text recorded" in done.stdout and done.returncode == 1


# ------------------------------------------------------------------- regrades
def _regrade(source_job: Path, job: Path, replies: dict, judge_model: str = "other-judge") -> Path:
    """What ``harbor jobs regrade`` writes: copied agent files, new verdicts, no agent run of its own."""
    for n, source in enumerate(sorted(source_job.glob("*/result.json"))):
        old = json.loads(source.read_text())
        item = int(old["task_name"].rsplit("__", 1)[1])
        trial_id = f"{source_job}-{item}"
        source.write_text(json.dumps({**old, "id": trial_id}))
        answer = source.parent / "artifacts" / "app" / "output" / "translation.txt"
        _trial(job, item, 100 + n, answer.read_text() if answer.is_file() else None, replies[item],
               judge_model=judge_model, ran=False, checksum="new")
        trial = job / f"ltbv1-{item}__{100 + n}"
        config = {"source_trial": {"action": "regrade", "type": "local", "trial_id": trial_id, "path": str(source.parent)}}
        _rewrite(trial / "result.json",
                 lambda r, e=old["exception_info"]: r.update(exception_info=e, config=config))  # exception carried over
        (trial / "config.json").write_text(json.dumps(config))
    config = json.loads((job / "config.json").read_text())
    (job / "config.json").write_text(json.dumps({**config, "agents": [{"name": "oracle", "kwargs": {}}]}))
    return job


def test_regraded_job_takes_the_agent_from_its_source_and_the_verdicts_from_the_regrade(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", FAIL)
    _trial(source, 2, 0, "b", PASS, exception="AgentTimeoutError")  # counts: a result of the agent
    _trial(source, 3, 0, "c", PASS, exception="ApiConnectionError")  # does not count
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS, 2: FAIL, 3: PASS})
    run = cp.harbor_run([job], [1, 2, 3])
    assert run["scored"] == {1: True, 2: False}
    assert run["not_counted"] == ["3: ApiConnectionError"]
    identity = dict(next(iter(run["identities"])))
    assert (identity["reasoning_effort"], identity["version"], identity["judge_model"]) == ("high", "0.171.0", "other-judge")


def test_regraded_job_keeps_the_sources_changed_limits(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS, multipliers={"agent_timeout_multiplier": 2.0})
    run = cp.harbor_run([_regrade(source, tmp_path / "run1-pro", {1: PASS})], [1])
    assert any("changed time limits" in p for p in run["problems"])


@pytest.mark.parametrize("change, match", [
    (lambda source, trial: (source / "artifacts/app/output/translation.txt").write_text("other"), "answer file differs"),
    (lambda source, trial: [_rewrite(trial / name, lambda c: (c.get("config") or c)["source_trial"].update(trial_id=None))
                            for name in ("config.json", "result.json")], "not the trial it was regraded"),
    (lambda source, trial: (source / "config.json").write_text((trial / "config.json").read_text()), "regrade of a regrade"),
    (lambda source, trial: (source / "result.json").unlink(), "is missing"),
    (lambda source, trial: _rewrite(source / "result.json", lambda r: r.update(id="x")), "not the trial it was regraded"),
    (lambda source, trial: _rewrite(source / "result.json", lambda r: r["agent_info"].update(version="0")), "agent differs"),
    (lambda source, trial: _rewrite(trial / "config.json", lambda c: c["source_trial"].update(type="hub")), "only a local"),
    (lambda source, trial: _rewrite(trial / "config.json", lambda c: c["source_trial"].update(trial_id="x")),
     "name different source trials"),
])
def test_regrade_that_does_not_match_its_source_is_refused(tmp_path, change, match):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS)
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS})
    change(source / "ltbv1-1__0", job / "ltbv1-1__100")
    with pytest.raises(cp.DataError, match=match):
        cp.harbor_trial(job / "ltbv1-1__100")


def test_a_copied_regrade_finds_its_source_next_to_it(tmp_path):
    source = _trial(tmp_path / "here" / "run1", 1, 0, "a", FAIL)
    _regrade(source, tmp_path / "here" / "run1-pro", {1: PASS})
    (tmp_path / "here").rename(tmp_path / "there")
    assert cp.harbor_run([tmp_path / "there" / "run1-pro"], [1])["scored"] == {1: True}
    (tmp_path / "there" / "run1").rename(tmp_path / "there" / "other")
    with pytest.raises(cp.DataError, match="is missing"):
        cp.harbor_run([tmp_path / "there" / "run1-pro"], [1])


@pytest.mark.parametrize("kind", ["RegradeError", "AgentTimeoutError"])  # the second one counts for an agent run
def test_a_failed_regrade_does_not_count(tmp_path, kind):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS)
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS})
    _rewrite(job / "ltbv1-1__100" / "result.json", lambda r: r.update(
        exception_info={"exception_type": kind, "exception_message": ""}, agent_execution={"started_at": "x"}))
    assert cp.harbor_run([job], [1])["not_counted"] == [f"1: the regrade failed: {kind}"]


@pytest.mark.parametrize("trial, why", [
    ({"score": False}, "no score from the verifier"),
    ({"score": False, "exception": "AgentTimeoutError"}, "no score from the verifier"),
    ({"exception": "VerifierTimeoutError"}, "VerifierTimeoutError"),
    ({"reward_valid": False}, "reward marked invalid"),
    ({"reward": None}, "disagree"),
    ({"judged": "b"}, "different text"),  # the stored answer changed after it was first judged
])
def test_a_regrade_of_an_attempt_that_did_not_count_does_not_count(tmp_path, trial, why):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS, **trial)
    run = cp.harbor_run([_regrade(source, tmp_path / "run1-pro", {1: PASS})], [1])
    assert run["scored"] == {} and why in run["not_counted"][0]


def test_a_job_with_regrades_and_normal_trials_is_refused(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS)
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS})
    _trial(job, 2, 0, "b", PASS)
    with pytest.raises(cp.DataError, match="only some of them are regrades"):
        cp.harbor_run([job], [1, 2])


def test_an_inherited_agent_failure_counts_when_harbor_changes_its_other_fields(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS, exception="AgentTimeoutError")
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS})
    _rewrite(job / "ltbv1-1__100" / "result.json", lambda r: r["exception_info"].update(policy_override="x"))
    assert cp.harbor_run([job], [1])["scored"] == {1: True}


def test_a_new_timeout_with_the_sources_message_does_not_count(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS, exception="AgentTimeoutError")
    job = _regrade(source, tmp_path / "run1-pro", {1: PASS})
    _rewrite(job / "ltbv1-1__100" / "result.json", lambda r: r["exception_info"].update(occurred_at="later"))
    assert cp.harbor_run([job], [1])["not_counted"] == ["1: the regrade failed: AgentTimeoutError"]


def test_a_failed_regrade_can_be_run_again_in_a_second_job(tmp_path, ids):
    original, harbor = _sides(tmp_path, [((1, 1), (1, 1)), ((1, 0), (1, 1))])
    runs = []
    for n, h in enumerate(Path(h) for h in harbor):
        jobs = [_regrade(h, tmp_path / f"{name}{n}", {1: PASS, 2: PASS}, judge_model=JUDGE) for name in ("pro", "again")]
        for trial in jobs[0].glob("ltbv1-1__*"):  # failed before the answer was copied
            (trial / "artifacts/app/output/translation.txt").unlink()
            _rewrite(trial / "result.json", lambda r: r.update(
                exception_info={"exception_type": "RuntimeError", "exception_message": "no container"}))
        shutil.rmtree(next(jobs[1].glob("ltbv1-2__*")))
        runs.append(",".join(map(str, jobs)))
    done = _cli(tmp_path, ids, original, runs)
    assert "the regrade failed: RuntimeError" in done.stdout and done.returncode == 0, done.stdout


def test_a_regrade_on_unchanged_task_files_has_their_checksum(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS, checksum="new")
    assert cp.harbor_run([_regrade(source, tmp_path / "run1-pro", {1: PASS})], [1])["checksums"] == {1: {"new"}}


def test_cli_refuses_two_regrades_of_one_run_and_sources_with_other_task_files(tmp_path, ids):
    original, harbor = _sides(tmp_path, [((1, 1), (1, 1)), ((1, 0), (1, 1))])
    harbor, replies = [Path(h) for h in harbor], {1: PASS, 2: PASS}
    pro = [_regrade(h, tmp_path / f"pro{n}", replies, judge_model=JUDGE) for n, h in enumerate(harbor)]
    assert _cli(tmp_path, ids, original, pro).returncode == 0
    twice = _regrade(harbor[0], tmp_path / "again", replies, judge_model=JUDGE)
    done = _cli(tmp_path, ids, original, [pro[0], twice])
    assert "given more than once" in done.stdout and done.returncode == 1
    copy = tmp_path / "copy"  # both jobs copied: another path, the same agent trials
    shutil.copytree(harbor[0], copy / harbor[0].name)
    shutil.copytree(twice, copy / "again")
    for path in (copy / "again").glob("*/*.json"):
        path.write_text(path.read_text().replace(f'"path": "{harbor[0]}', f'"path": "{copy / harbor[0].name}'))
    done = _cli(tmp_path, ids, original, [pro[0], copy / "again"])
    assert "same agent trials" in done.stdout and done.returncode == 1
    _rewrite(next(harbor[1].glob("ltbv1-1__*")) / "result.json", lambda r: r.update(task_checksum="other"))
    done = _cli(tmp_path, ids, original, pro)
    assert "Item 1: Harbor trials ran on different task files" in done.stdout and done.returncode == 1


def test_one_run_takes_one_scored_regrade_of_an_agent_trial(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS)
    jobs = [_regrade(source, tmp_path / name, {1: reply}, judge_model=JUDGE)
            for name, reply in (("pro", PASS), ("again", FAIL))]
    for order in (jobs, jobs[::-1]):  # without the check, the order decides the score
        run = cp.harbor_run(order, [1])
        assert any("judged again more than once" in p for p in run["problems"]), run["problems"]


def test_a_regrade_counts_only_for_the_first_counted_attempt_of_its_source(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "first", FAIL, started="2026-12-13T05:00:00Z")
    _trial(source, 1, 1, "second", PASS, started="2026-12-13T06:00:00Z")
    job = _regrade(source, tmp_path / "pro", {1: PASS}, judge_model=JUDGE)
    for trial in job.glob("ltbv1-1__*"):  # the helper names trials by item: one id per attempt here
        origin = Path(json.loads((trial / "config.json").read_text())["source_trial"]["path"])
        _rewrite(origin / "result.json", lambda r, n=origin.name: r.update(id=n))
        for name in ("config.json", "result.json"):
            _rewrite(trial / name, lambda r, n=origin.name: (r.get("config") or r)["source_trial"].update(trial_id=n))
        if origin.name.endswith("__0"):
            _rewrite(trial / "result.json", lambda r: r.update(
                exception_info={"exception_type": "RuntimeError", "exception_message": "no container"}))
    run = cp.harbor_run([job], [1])
    assert 1 not in run["scored"] and any("only a later attempt was judged again" in p for p in run["problems"]), run
    assert cp.compare([1], {"original": [], "harbor": [run]})[0] is False
    again = tmp_path / "again"  # the first attempt judged again in a second job: its verdict counts, in any order
    shutil.copytree(job, again)
    for trial in again.glob("ltbv1-1__*"):
        origin = json.loads((trial / "config.json").read_text())["source_trial"]["path"]
        if origin.endswith("__0"):
            _rewrite(trial / "result.json", lambda r: r.update(exception_info=None))
        else:
            shutil.rmtree(trial)
    for order in ([job, again], [again, job]):
        run = cp.harbor_run(order, [1])
        assert run["scored"] == {1: True} and run["problems"] == [], run  # the regrade passed it


def test_a_regrade_on_other_rules_than_its_source_is_refused(tmp_path):
    source = _trial(tmp_path / "run1", 1, 0, "a", PASS)
    job = _regrade(source, tmp_path / "pro", {1: PASS}, judge_model=JUDGE)
    _rewrite(next(job.glob("ltbv1-1__*")) / "verifier" / "score.json",
             lambda r: r["rules"][0].update(rule="another rule"))
    with pytest.raises(cp.DataError, match="other rules than its source"):
        cp.harbor_run([job], [1])


def test_the_report_says_that_a_run_was_judged_again(tmp_path, ids):
    original, harbor = _sides(tmp_path, [((1, 1), (1, 1)), ((1, 0), (1, 1))])
    pro = [_regrade(Path(h), tmp_path / f"pro{n}", {1: PASS, 2: PASS}, judge_model=JUDGE) for n, h in enumerate(harbor)]
    done = _cli(tmp_path, ids, original, pro)
    assert done.returncode == 0, done.stdout
    assert done.stdout.count("judged again (harbor jobs regrade)") == 2
    assert "judged again on other task files than the agents ran on" in done.stdout
    assert "judged again" not in _cli(tmp_path, ids, original, harbor).stdout


# ------------------------------------------------------- the agent's transcript
@pytest.mark.parametrize("events, ending", [
    ((STARTED, WORKING, DONE), "finished"),
    ((DONE, WORKING), "finished"),  # an item event after the turn's end starts no turn
    ((STARTED, WORKING, LIMIT), "output limit"),
    ((STARTED, WORKING, RELAY), "failed"),
    ((STARTED, RELAY, STARTED, WORKING), "failed"),  # a later event does not hide the failed turn
    ((STARTED, RELAY, {"type": "item.completed", "item": {"type": "agent_message"}}), "failed"),
    ((STARTED, {"type": "turn.failed", "error": {"message": "Codex ran out of room in the model's context window. "
                                                            "Start a new thread or clear earlier history."}}),
     "context limit"),
    ((STARTED, {"type": "turn.failed", "error": {"message": "Incomplete response returned, reason: content_filter"}}),
     "refusal"),
    ((STARTED, {"type": "turn.failed", "error": {"message": "relay: upstream said 'Incomplete response returned, "
                                                            "reason: max_output_tokens'"}}), "failed"),
    ((STARTED, RELAY, STARTED, DONE), "finished"),
    ((STARTED, {"type": "turn.failed", "error": {"message": "400 Invalid value for max_output_tokens"}}), "failed"),
    ((STARTED, WORKING, {"type": "error", "message": "Reconnecting... 1/5"}), "unfinished"),
    ((STARTED, {"type": "error", "message": LIMIT["error"]["message"]}), "unfinished"),  # no turn end recorded
    ((DONE, STARTED, WORKING), "unfinished"),
    ((), "unfinished"),
])
def test_how_a_codex_transcript_ends(tmp_path, events, ending):
    _transcript(tmp_path, "s1", *events)
    assert cp.agent_ending(tmp_path / "agent" / "codex.txt") == (ending, "s1")


def test_a_missing_or_eventless_transcript_is_no_transcript(tmp_path):
    assert cp.agent_ending(tmp_path / "agent" / "codex.txt") == ("no transcript", None)
    _transcript(tmp_path, None)
    assert cp.agent_ending(tmp_path / "agent" / "codex.txt") == ("no transcript", None)
    (tmp_path / "agent" / "codex.txt").write_text('{"type": "turn.failed", "error": {"message": "stream disc')  # cut off
    assert cp.agent_ending(tmp_path / "agent" / "codex.txt") == ("no transcript", None)


@pytest.mark.parametrize("ending, failure, agent, session, counts", [
    ("finished", None, "codex", "s", True), ("output limit", "NonZeroAgentExitCodeError", "codex", "s", True),
    ("context limit", "NonZeroAgentExitCodeError", "codex", "s", True),
    ("refusal", "NonZeroAgentExitCodeError", "codex", "s", True),
    ("unfinished", "AgentTimeoutError", "codex", "s", True),
    ("unfinished", "NonZeroAgentExitCodeError", "codex", "s", False), ("unfinished", None, "codex", "s", False),
    ("failed", "NonZeroAgentExitCodeError", "codex", "s", False), ("failed", None, "codex", "s", False),
    ("failed", "ContextWindowExceededError", "codex", "s", True),
    ("no transcript", None, "codex", None, False), ("no transcript", None, "oracle", None, True),
    ("finished", None, "codex", None, False),  # a transcript without a session id cannot be told from a copy
])
def test_which_transcript_endings_are_a_result_of_the_agent(ending, failure, agent, session, counts):
    assert (cp.ending_objection(ending, failure, agent, session) is None) is counts


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_an_attempt_whose_turn_failed_on_the_provider_is_not_counted(tmp_path, ids, side):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    case = originals[0] / "ltbv1-2" if side == "original" else Path(harbors[0]) / "ltbv1-2__1"
    _transcript(case, "s1", STARTED, WORKING, LIMIT)  # the output limit is a result of the agent
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 0 and "agent endings: finished 1, output limit 1" in done.stdout
    for events, why in (((STARTED, WORKING, RELAY), "the agent's last turn failed with another message"),
                        ((STARTED, WORKING), "no turn end and the attempt did not reach the time limit")):
        _transcript(case, "s1", *events)
        done = _cli(tmp_path, ids, originals, harbors)
        assert done.returncode == 1 and "INCOMPLETE" in done.stdout and "without a score: 2" in done.stdout
        assert "attempt not counted: 2: " in done.stdout and why in done.stdout
    (case / "agent" / "codex.txt").unlink()
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 1 and "attempt not counted: 2: no Codex transcript" in done.stdout


def test_a_rerun_replaces_an_attempt_that_failed_on_the_provider(tmp_path):
    job = _trial(tmp_path / "run1", 1, 1, "t1", FAIL, exception="NonZeroAgentExitCodeError")
    _transcript(job / "ltbv1-1__1", "s1", STARTED, WORKING, RELAY)
    assert cp.harbor_run([job], [1])["scored"] == {}
    retry = _trial(tmp_path / "run1-retry", 1, 2, "t1", PASS, started="2026-12-13T06:00:00Z")
    run = cp.harbor_run([job, retry], [1])
    assert run["scored"] == {1: True} and run["endings"] == {1: "finished"} and run["problems"] == []


def test_the_fork_side_leaves_an_attempt_that_failed_on_the_provider_unscored(tmp_path):
    run_dir = _fork(tmp_path / "o", [(1, "agent_error", "t1", FAIL), (2, "timeout", "t2", PASS)])
    run = cp.original_run(run_dir, [1, 2])
    assert run["scored"] == {1: False, 2: True} and run["endings"] == {1: "output limit", 2: "unfinished"}
    _transcript(run_dir / "ltbv1-1", "s1", STARTED, WORKING, RELAY)
    run = cp.original_run(run_dir, [1, 2])
    assert run["scored"] == {2: True} and "last turn failed" in run["not_counted"][0]


def test_a_rerun_replaces_a_regraded_attempt_that_failed_on_the_provider(tmp_path):
    job = _trial(tmp_path / "run1", 1, 1, "t1", FAIL, exception="NonZeroAgentExitCodeError")
    _transcript(job / "ltbv1-1__1", "s1", STARTED, WORKING, RELAY)
    retry = _trial(tmp_path / "run1-retry", 1, 2, "t1", FAIL, started="2026-12-13T06:00:00Z")
    regrades = [_regrade(job, tmp_path / "run1-pro", {1: FAIL}), _regrade(retry, tmp_path / "run1-retry-pro", {1: PASS})]
    run = cp.harbor_run(regrades, [1])
    assert run["scored"] == {1: True} and run["endings"] == {1: "finished"}
    assert run["sessions"] == [str(retry / "ltbv1-1__2")]  # the session of the counted attempt's source trial


def test_a_regrade_reads_the_transcript_of_its_source_trial(tmp_path):
    source = _trial(tmp_path / "run1", 1, 1, "t1", FAIL, exception="AgentTimeoutError")
    run = cp.harbor_run([_regrade(source, tmp_path / "run1-pro", {1: PASS})], [1])
    assert run["scored"] == {1: True} and run["endings"] == {1: "unfinished"}  # the source's time limit counts
    _transcript(source / "ltbv1-1__1", "s1", STARTED, WORKING, RELAY)
    run = cp.harbor_run([tmp_path / "run1-pro"], [1])
    assert run["scored"] == {} and "last turn failed" in run["not_counted"][0]
    (source / "ltbv1-1__1" / "agent" / "codex.txt").unlink()
    _transcript(tmp_path / "run1-pro" / "ltbv1-1__1", "s1", STARTED, WORKING, DONE)  # the regrade's own folder is not read
    run = cp.harbor_run([tmp_path / "run1-pro"], [1])
    assert run["scored"] == {} and "no Codex transcript" in run["not_counted"][0]


def test_cli_refuses_a_copied_original_run(tmp_path, ids):
    originals, harbors = _sides(tmp_path, [((True, False), (True, False)), ((True, True), (True, True))])
    assert _cli(tmp_path, ids, originals, harbors).returncode == 0
    shutil.rmtree(originals[1])
    shutil.copytree(originals[0], originals[1])  # another path, the same agent sessions
    done = _cli(tmp_path, ids, originals, harbors)
    assert done.returncode == 1 and "the same Codex session" in done.stdout


def test_the_report_names_judge_replies_without_a_verdict(tmp_path):
    run = cp.original_run(_fork(tmp_path / "o", [(1, "ok", "t1", ['"teapot"', "pass"]), (2, "ok", "t2", PASS)]), [1, 2])
    assert run["judge_no_verdict"] == {1: 1} and run["scored"] == {1: False, 2: True}
    _, lines, _ = cp.compare([1, 2], {"original": [run], "harbor": []})
    assert any("the judge gave no usable reply to 1 requests" in line for line in lines)


def test_id_lists():
    assert len(read_id_list(ROOT / "parity" / "parity_ids.txt")) == 69
    assert len(read_id_list(ROOT / "parity" / "sanity_ids.txt")) == 6


def test_reads_the_harbor_codex_probe_job():
    # A real Harbor 0.28.0 Codex job (two sanity items), when it is on this machine.
    job = ROOT.parents[1] / "jobs" / "ltb-probe-codex-deepseek-high"
    if not job.is_dir():
        pytest.skip("the probe job is not on this machine")
    run = cp.harbor_run([job], [149, 742])
    assert set(run["scored"]) == {149, 742} and run["problems"] == []
    identity = dict(next(iter(run["identities"])))
    assert identity["agent"] == "codex" and identity["version"] == "0.171.0"
    assert identity["upstream_commit"] == UPSTREAM_COMMIT and identity["data_revision"] == HF_REVISION
