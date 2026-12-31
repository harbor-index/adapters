"""Official pooled AgentIF metrics from a Harbor job.

    uv run agentif-aggregate jobs/<job-dir> [--split full|parity|sanity] [--json out.json]

Harbor's job score is the mean of each task's `reward` (that task's ISR). AgentIF's official
numbers are pooled instead:

- CSR = passed / scored over every constraint of every instruction (micro average), and
- ISR = instructions whose scored constraints all pass / instructions with >= 1 scored
  constraint (an instruction with no scored constraint is left out, as upstream does).

The pooled numbers come from the unmodified upstream ``compute_accuracy`` over the per-task
upstream results the verifier saved. A trial counts only if Harbor's own record says it
finished with a valid reward (``TrialResult.reward_valid``, i.e. Harbor's error policy) and the
verifier's files agree with that record: same task, same rewards, rewards that follow from the
saved upstream result. Everything else is reported by kind:

- missing:     an expected task with no trial in the job
- unfinished:  a trial directory without a finished result.json
- malformed:   a result.json or verifier file that does not parse or lacks required data
- invalid:     a finished trial without a valid reward (judge failure, fatal model error,
               missing oracle, verifier timeout, ...)
- mismatched:  files that disagree on the task or the rewards
- duplicated:  more than one trial for the same task
- unexpected:  a trial for a task outside the expected split

Trials with a valid reward that still recorded an exception (an agent timeout, say) are scored,
as Harbor scores them, and listed separately. The job is complete only when every expected task
has exactly one scored trial and nothing else is wrong. Exit status: 0 complete, 1 incomplete.

Upstream's prediction stage also aborts a whole run after 8 consecutive failed predictions. A
Harbor job has no such stop, so the same rule is applied here, per job: predictions that failed
after upstream's retries (scored as "" like upstream) are ordered by when the agent finished,
and 8 in a row makes the job incomplete.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from harbor.models.trial.result import TrialResult
from pydantic import ValidationError

from .adapter import SPLITS, index_of, split_task_ids

UPSTREAM_CODE_DIR = Path(__file__).resolve().parent / "upstream" / "code4eval"
HARBOR_REWARD_KEYS = ("reward", "csr", "isr_applicable", "prediction_null")
MAX_CONSECUTIVE_FAILURES = 8  # upstream 0.prediction_api.py --max_consecutive_failures default


def load_evaluation_module():
    if str(UPSTREAM_CODE_DIR) not in sys.path:
        sys.path.insert(0, str(UPSTREAM_CODE_DIR))
    spec = importlib.util.spec_from_file_location(
        "agentif_upstream_evaluation_api", UPSTREAM_CODE_DIR / "1.evaluation_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args)


def expected_rewards(upstream, result: dict) -> dict:
    """reward.json values that follow from one upstream result (same rule as the verifier)."""
    report = _quiet(upstream.compute_accuracy, [result])
    csr, isr = report["CSR"], report["ISR"]
    return {
        "reward": int(isr["total"] == 1 and isr["correct"] == 1),
        "csr": csr["correct"] / csr["total"] if csr["total"] else 0.0,
        "isr_applicable": int(isr["total"]),
        "prediction_null": int(bool(result.get("prediction_null"))),
    }


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def short_task_name(name: str | None) -> str | None:
    return name.split("/")[-1] if name else None


def inspect_trial(trial_dir: Path, upstream) -> dict:
    """Classify one trial directory. Returns a dict with `kind` and the details behind it."""
    info: dict = {"trial": trial_dir.name, "task": trial_dir.name.split("__")[0], "exceptions": []}
    result_path = trial_dir / "result.json"
    if not result_path.is_file():
        return {**info, "kind": "unfinished", "detail": "no result.json"}
    try:
        result = TrialResult.model_validate_json(result_path.read_text(encoding="utf-8"))
    except (ValidationError, ValueError, UnicodeDecodeError) as exc:
        return {**info, "kind": "malformed", "detail": f"result.json: {str(exc)[:300]}"}

    task = short_task_name(result.task_name)
    info["task"] = task
    info["agent"] = result.agent_info.name
    info["exceptions"] = [
        {
            "type": e.exception_type,
            "message": e.exception_message[:300],
            "has_valid_reward": e.policy.has_valid_reward,
            "graded": e.policy.should_grade,
        }
        for e in result.recorded_exceptions()
    ]
    if result.agent_execution and result.agent_execution.finished_at:
        info["agent_finished_at"] = result.agent_execution.finished_at.isoformat()
    prediction_file = trial_dir / "agent" / "prediction.json"
    if prediction_file.is_file():
        with contextlib.suppress(ValueError, UnicodeDecodeError):
            prediction = _read_json(prediction_file)
            info["prediction_failed"] = "prediction_failed" in prediction
            info["fatal"] = prediction.get("fatal")
            info["agent_config"] = json.dumps(
                {"mode": prediction.get("mode"), "request": prediction.get("request")}, sort_keys=True
            )

    if result.finished_at is None:
        return {**info, "kind": "unfinished", "detail": "result.json has no finished_at"}

    path_name = Path(str(getattr(result.task_id, "path", "") or "")).name or None
    names = {task, path_name, trial_dir.name.split("__")[0]} - {None}
    if len(names) != 1:
        return {**info, "kind": "mismatched", "detail": f"task names disagree: {sorted(names)}"}

    record_path = trial_dir / "verifier" / "agentif_result.json"
    record = None
    if record_path.is_file():
        try:
            record = _read_json(record_path)
        except (ValueError, UnicodeDecodeError) as exc:
            return {**info, "kind": "malformed", "detail": f"agentif_result.json: {str(exc)[:200]}"}
    info["verifier_status"] = (record or {}).get("status")
    info["condition_replies"] = ((record or {}).get("condition_replies") or {}).get("counts")

    if not result.reward_valid:
        reasons = [e["type"] for e in info["exceptions"]] or ["no verifier reward"]
        return {**info, "kind": "invalid", "detail": ", ".join(reasons)}

    # Harbor says the reward is valid: the verifier's files must back it up.
    if record is None:
        return {**info, "kind": "malformed", "detail": "valid reward but no verifier/agentif_result.json"}
    if record.get("status") != "scored":
        return {
            **info,
            "kind": "mismatched",
            "detail": f"valid reward but verifier status {record.get('status')!r}",
        }
    if short_task_name(record.get("task")) != task:
        return {**info, "kind": "mismatched", "detail": f"verifier task {record.get('task')!r} != {task!r}"}
    try:
        if record.get("upstream_index") != index_of(task):
            return {**info, "kind": "mismatched", "detail": f"upstream_index {record.get('upstream_index')}"}
    except ValueError as exc:
        return {**info, "kind": "mismatched", "detail": str(exc)}
    try:
        reward_file = _read_json(trial_dir / "verifier" / "reward.json")
        saved = {k: record["rewards"][k] for k in HARBOR_REWARD_KEYS}
        recomputed = expected_rewards(upstream, record["result"])
    except (FileNotFoundError, ValueError, KeyError, TypeError) as exc:
        return {**info, "kind": "malformed", "detail": f"verifier rewards: {type(exc).__name__}: {exc}"}
    harbor_rewards = dict(result.verifier_result.rewards or {})
    if not (harbor_rewards == reward_file == saved == recomputed):
        return {
            **info,
            "kind": "mismatched",
            "detail": f"rewards differ: harbor={harbor_rewards} reward.json={reward_file} "
            f"agentif_result={saved} recomputed={recomputed}",
        }
    return {**info, "kind": "scored", "record": record, "rewards": recomputed}


def longest_failure_streak(trials: list[dict]) -> int:
    """Longest run of failed predictions, in the order the agents finished (as_completed upstream)."""
    ordered = sorted(
        (t for t in trials if "prediction_failed" in t), key=lambda t: t.get("agent_finished_at") or ""
    )
    best = streak = 0
    for t in ordered:
        streak = streak + 1 if (t["prediction_failed"] or t.get("fatal")) else 0
        best = max(best, streak)
    return best


def summarize(job_dir: Path, expected_ids: list[str]) -> dict:
    upstream = load_evaluation_module()
    trials = [inspect_trial(p, upstream) for p in sorted(job_dir.iterdir()) if p.is_dir()]
    expected = set(expected_ids)

    by_task: dict[str, list[dict]] = defaultdict(list)
    for t in trials:
        by_task[t["task"]].append(t)
    duplicated = sorted(task for task, ts in by_task.items() if len(ts) > 1 and task in expected)
    unexpected = sorted(t["trial"] for t in trials if t["task"] not in expected)
    missing = sorted(expected - set(by_task), key=index_of)

    scored = [
        t for t in trials if t["kind"] == "scored" and t["task"] in expected and t["task"] not in duplicated
    ]
    problems = [t for t in trials if t["kind"] != "scored"]
    streak = longest_failure_streak(trials)
    agent_configs = sorted({t["agent_config"] for t in trials if t.get("agent_config")})

    report = _quiet(upstream.compute_accuracy, [t["record"]["result"] for t in scored]) if scored else None
    rewards = [t["rewards"]["reward"] for t in scored]
    condition_counts: Counter = Counter()
    for t in scored:
        condition_counts.update(t.get("condition_replies") or {})

    reasons = []
    if missing:
        reasons.append(f"{len(missing)} expected task(s) have no trial")
    if problems:
        reasons.append(f"{len(problems)} trial(s) not scored: {dict(Counter(t['kind'] for t in problems))}")
    if duplicated:
        reasons.append(f"{len(duplicated)} task(s) have more than one trial")
    if unexpected:
        reasons.append(f"{len(unexpected)} trial(s) outside the expected split")
    if streak >= MAX_CONSECUTIVE_FAILURES:
        reasons.append(
            f"{streak} consecutive failed predictions (upstream aborts a run at {MAX_CONSECUTIVE_FAILURES})"
        )
    if len(agent_configs) > 1:
        reasons.append(f"{len(agent_configs)} different agent model configs/modes in one job")
    if len(scored) != len(expected) and not reasons:
        reasons.append(f"{len(scored)} scored tasks for {len(expected)} expected")

    return {
        "job_dir": str(job_dir),
        "expected_tasks": len(expected),
        "scored_tasks": len(scored),
        "complete": not reasons,
        "incomplete_reasons": reasons,
        "missing_tasks": missing,
        "duplicated_tasks": duplicated,
        "unexpected_trials": unexpected,
        "problem_trials": [
            {k: t.get(k) for k in ("trial", "task", "kind", "detail", "verifier_status", "exceptions")}
            for t in problems
        ],
        # Scored as Harbor scores them (valid reward), but an exception was recorded.
        "scored_with_exceptions": [
            {"trial": t["trial"], "task": t["task"], "exceptions": t["exceptions"]}
            for t in scored
            if t["exceptions"]
        ],
        "prediction_failures": sum(1 for t in trials if t.get("prediction_failed")),
        "longest_prediction_failure_streak": streak,
        # Official AgentIF numbers (upstream compute_accuracy over the pooled results).
        "official_pooled": None
        if report is None
        else {
            "CSR": report["CSR"],
            "ISR": report["ISR"],
            "by_constraint_presentation_type": report["by_constraint_presentation_type"],
            "by_constraint_type": report["by_constraint_type"],
            "meta_constraints": report["meta_constraints"],
            "failure_stats": report["failure_stats"],
        },
        # Harbor's own job metric: mean of per-task `reward` (task-level ISR) over scored trials.
        "harbor_task_mean_reward": sum(rewards) / len(rewards) if rewards else None,
        "tasks_without_scored_constraints": sum(1 for t in scored if not t["rewards"]["isr_applicable"]),
        # Conditional judge replies over scored tasks; "empty"/"other" were read as
        # "condition not met" (upstream rule) without a clean NO.
        "condition_replies": dict(condition_counts),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("job_dir", type=Path)
    parser.add_argument(
        "--split", choices=SPLITS, default="full", help="expected task set (default: all 707)"
    )
    parser.add_argument("--task-ids", nargs="+", default=None, help="expected task ids instead of a split")
    parser.add_argument("--json", type=Path, default=None, help="also write the summary here")
    args = parser.parse_args()
    if args.task_ids:
        for t in args.task_ids:
            index_of(t)
        expected = args.task_ids
    else:
        expected = split_task_ids(args.split)

    summary = summarize(args.job_dir, expected)
    if args.json:
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    official = summary["official_pooled"]
    status = "complete" if summary["complete"] else "INCOMPLETE - not an official AgentIF result"
    print(f"Job: {summary['job_dir']} ({status})")
    print(f"Scored tasks: {summary['scored_tasks']}/{summary['expected_tasks']}")
    for reason in summary["incomplete_reasons"]:
        print(f"  incomplete: {reason}")
    if official:
        print(
            f"Pooled CSR: {official['CSR']['accuracy']:.4f} "
            f"({official['CSR']['correct']}/{official['CSR']['total']})"
        )
        print(
            f"Pooled ISR: {official['ISR']['accuracy']:.4f} "
            f"({official['ISR']['correct']}/{official['ISR']['total']})"
        )
        print(
            f"Harbor mean task reward (task-level ISR, scored tasks): "
            f"{summary['harbor_task_mean_reward']:.4f}"
        )
    for t in summary["problem_trials"]:
        print(f"  {t['kind']}: {t['trial']}: {t['detail']}")
    for t in summary["scored_with_exceptions"]:
        print(f"  scored with exception: {t['trial']}: {[e['type'] for e in t['exceptions']]}")
    sys.exit(0 if summary["complete"] else 1)


if __name__ == "__main__":
    main()
