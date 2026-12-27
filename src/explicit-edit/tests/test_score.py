"""parity/score.py applies the original's first-exact rule to both sides."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("score", ROOT / "parity" / "score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)

IDS = [e["id"] for e in json.loads((ROOT / "src/explicit_edit/parity_tasks.json").read_text())["included"]]

# Harbor trial kinds: exception type, reward, reward_valid (as Harbor v0.27 writes them).
HARBOR_KINDS = {
    "pass": (None, 1.0, True),
    "fail": (None, 0.0, True),
    "timeout": ("AgentTimeoutError", 1.0, True),
    "nonzero": ("NonZeroAgentExitCodeError", 1.0, True),
    # Codex exited non-zero and Harbor refined the class; ApiError rewards are "not valid".
    "api500": ("ApiInternalServerError", 1.0, False),
    "ratelimit": ("ApiRateLimitError", 1.0, False),
    "context": ("ContextWindowExceededError", 1.0, True),
    "refusal": ("AgentSafetyRefusalError", 1.0, True),
    "network": ("NetworkConnectionError", 1.0, False),
    "errevent": (None, 1.0, True),
    "infra": ("RewardFileNotFoundError", None, False),
    "auth": ("AgentAuthenticationError", None, False),
    "badreward": (None, 0.5, True),
    "invalid": (None, 1.0, False),
    "nolog": (None, 1.0, True),
}


def harbor_job(root: Path, special: dict[str, str], agent: str = "codex", config: dict | None = None) -> Path:
    for i, task_id in enumerate(IDS):
        kind = special.get(task_id, "pass")
        exception, reward, valid = HARBOR_KINDS[kind]
        trial = root / f"{task_id}__{i}"
        (trial / "agent" / "sessions").mkdir(parents=True)
        result = {
            "task_name": f"explicit-edit/explicit-edit__{task_id}",
            "agent_info": {"name": agent, "version": "0.179.0"},
            "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
            "reward_valid": valid,
            "exception_info": {"exception_type": exception} if exception else None,
            "agent_execution": {"started_at": "2026-12-22T00:00:00Z", "finished_at": "2026-12-22T00:00:40Z"},
            "config": config or {"agent": {}},
        }
        (trial / "result.json").write_text(json.dumps(result))
        events = ['{"type":"thread.started"}', "stderr noise", '{"type":"item.completed","item":{"type":"error"}}']
        if kind == "errevent":
            events.append('{"type":"error","message":"Reconnecting... 2/5 (stream disconnected)"}')
        if kind != "nolog":
            (trial / "agent" / "codex.txt").write_text("\n".join(events))
        (trial / "agent" / "sessions" / "r.jsonl").write_text(
            '{"timestamp":"2026-12-22T00:00:04Z"}\n{"timestamp":"2026-12-22T00:00:39Z"}\n'
        )
    return root


def original_run(root: Path, special: dict[str, str]) -> Path:
    for task_id in IDS:
        kind = special.get(task_id, "pass")
        trial = root / "trials" / f"{task_id}__codex"
        trial.mkdir(parents=True)
        result = {
            "taskId": task_id,
            "attempt": 1,
            "exitCode": {"nonzero": 1, "signal": None}.get(kind, 0),
            "signal": "SIGKILL" if kind == "signal" else None,
            "timedOut": kind == "timeout",
            "errors": [{"type": "turn.failed", "error": {"message": "unexpected status 503"}}]
            if kind == "errevent"
            else [],
            "processSeconds": 30,
            "passed": kind == "pass",
        }
        if kind == "infra":
            result["error"] = "Error: bwrap failed\n    at runHarness (scripts/harness-runtime.mjs:290:11)"
        elif kind == "workspace":
            result["error"] = (
                "Error: EACCES: permission denied, scandir '/w/sub'\n"
                "    at compareExplicitFiles (src/suites/explicit-edit/files.ts:12:20)"
            )
        elif kind != "nocomparison":
            (trial / "comparison.json").write_text(json.dumps({"exactMatch": kind != "fail"}))
        (trial / "result.json").write_text(json.dumps(result))
    retry = root / "trials" / f"{IDS[0]}__r02__codex"
    retry.mkdir()
    (retry / "result.json").write_text(json.dumps({"taskId": IDS[0], "attempt": 2, "exitCode": 0, "errors": []}))
    return root


def harbor_run(tmp_path, special, **kwargs):
    return score.summarize_run("h", score.harbor_trials(harbor_job(tmp_path / "h", special, **kwargs)), IDS)


def original(tmp_path, special):
    return score.summarize_run("o", score.original_trials(original_run(tmp_path / "o", special)), IDS)


@pytest.mark.parametrize("kind", ["timeout", "nonzero", "errevent"])
def test_raw_pass_with_execution_failure_is_gated_fail_on_both_sides(tmp_path, kind):
    for side, run in (("harbor", harbor_run(tmp_path, {IDS[0]: kind})), ("original", original(tmp_path, {IDS[0]: kind}))):
        assert run["complete"], side
        assert run["rawPasses"] == 22 and run["gatedPasses"] == 21, side
        assert run["rawPassButGatedFail"] == [IDS[0]], side


@pytest.mark.parametrize("kind", ["api500", "ratelimit", "context", "refusal", "network"])
def test_harbor_refined_non_zero_exits_are_scored_failures(tmp_path, kind):
    # The original records exitCode != 0 for these runs and scores them 0.
    run = harbor_run(tmp_path, {IDS[2]: kind})
    assert run["complete"] and run["infraTrials"] == []
    assert run["nonZeroExits"] == 1 and run["gatedPasses"] == 21 and run["rawPasses"] == 22


@pytest.mark.parametrize("kind", ["infra", "auth", "badreward", "invalid", "nolog"])
def test_harbor_infra_failures_make_run_incomplete(tmp_path, kind):
    run = harbor_run(tmp_path, {IDS[3]: kind})
    assert not run["complete"] and run["missingOrInfra"] == [IDS[3]] and run["gatedScore"] is None


@pytest.mark.parametrize("kind", ["infra", "nocomparison"])
def test_original_infra_failures_make_run_incomplete(tmp_path, kind):
    run = original(tmp_path, {IDS[3]: kind})
    assert not run["complete"] and run["missingOrInfra"] == [IDS[3]]


def test_original_signal_kill_is_a_failure(tmp_path):
    run = original(tmp_path, {IDS[4]: "signal"})
    assert run["complete"] and run["nonZeroExits"] == 1 and run["gatedPasses"] == 21


def test_original_comparison_throw_scores_zero_like_harbor(tmp_path):
    run = original(tmp_path, {IDS[5]: "workspace"})
    assert run["complete"] and run["infraTrials"] == []
    assert run["rawPasses"] == 21 and run["gatedPasses"] == 21


def test_original_disagreeing_with_upstream_passed_is_flagged(tmp_path):
    root = original_run(tmp_path / "o", {})
    path = root / "trials" / f"{IDS[6]}__codex" / "result.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "passed": False}))
    run = score.summarize_run("o", score.original_trials(root), IDS)
    assert not run["complete"] and run["upstreamPassedMismatch"] == [IDS[6]]


def test_original_recovery_run_is_rejected(tmp_path):
    root = original_run(tmp_path / "o", {})
    path = root / "trials" / f"{IDS[0]}__codex" / "result.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "recovery": {}}))
    with pytest.raises(score.RunError, match="recoveries"):
        score.original_trials(root)


def test_harbor_job_from_another_agent_is_rejected(tmp_path):
    with pytest.raises(score.RunError, match="agent"):
        score.harbor_trials(harbor_job(tmp_path / "h", {}, agent="oracle"))


def test_original_retries_are_ignored(tmp_path):
    assert len(score.original_trials(original_run(tmp_path / "o", {}))) == 22


def test_provider_error_events_are_counted(tmp_path):
    run = harbor_run(tmp_path, {IDS[1]: "errevent"})
    assert run["trialsWithProviderErrorEvents"] == 1
    assert run["harborOverheadSeconds"]["mean"] == pytest.approx(5.0)
    assert original(tmp_path, {IDS[1]: "errevent"})["trialsWithProviderErrorEvents"] == 1


def test_provider_hint_only_reads_the_message():
    assert not score._is_provider_error({"type": "error", "message": "bad edit", "id": "abc5000"})
    assert score._is_provider_error({"type": "turn.failed", "error": {"message": "HTTP 429 Too Many Requests"}})


def test_near_limit_uses_timeout_multiplier(tmp_path):
    assert harbor_run(tmp_path / "a", {})["nearTimeLimit"] == []
    # A 40 s run against 120 s x 0.4 = 48 s is within 10 s of the limit.
    slow = harbor_run(tmp_path / "b", {}, config={"agent": {}, "timeout_multiplier": 0.4})
    assert len(slow["nearTimeLimit"]) == 22


def test_bad_manifest_is_a_clean_error(tmp_path, monkeypatch, capsys):
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"included": [{"name": "x"}]}))
    monkeypatch.setattr(sys, "argv", ["score.py", "--manifest", str(manifest)])
    assert score.main() == 2
    assert capsys.readouterr().err.startswith("error:")


def test_mean_sem_and_overlap():
    stats = score.mean_sem([0.5, 0.6, 0.7])
    assert stats["mean"] == pytest.approx(0.6)
    assert stats["sem"] == pytest.approx(0.1 / 3**0.5)
    assert score.overlap(stats, score.mean_sem([0.7, 0.8])) is True
    assert score.overlap(stats, score.mean_sem([0.8, 0.9])) is False
