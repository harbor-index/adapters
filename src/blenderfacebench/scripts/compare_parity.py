"""Compare complete, paired Harbor jobs without treating missing trials as zero."""

import argparse
import json
import math
import statistics
from datetime import datetime
from pathlib import Path

from blenderfacebench.adapter import PARITY_IDS

METRICS = ("f005", "f02", "hidden_iou")


def check_execution(file: Path, trial: dict, reviewed: bool) -> None:
    # Harbor 0.24.0 records finish times even on failure. Timestamps alone
    # cannot distinguish a normal budget stop from an infrastructure error.
    if "exception_info" not in trial:
        raise ValueError(f"Missing exception state: {file}")
    error = trial["exception_info"]
    if error is not None and (
        not reviewed or error.get("exception_type") != "AgentTimeoutError"
    ):
        raise ValueError(f"Trial exception: {file}")
    if reviewed and error is None:
        raise ValueError(f"Not a deadline trial: {file}")
    if (
        trial.get("step_results")
        or trial.get("verifier_environment_mode") != "separate"
    ):
        raise ValueError(f"Expected a single isolated verifier: {file}")
    agent = trial.get("agent_execution") or {}
    verifier = trial.get("verifier") or {}
    try:
        start, end, verify, verified, finished = map(
            datetime.fromisoformat,
            (
                agent.get("started_at"),
                agent.get("finished_at"),
                verifier.get("started_at"),
                verifier.get("finished_at"),
                trial.get("finished_at"),
            ),
        )
        if not start < end <= verify < verified <= finished:
            raise ValueError
        # The upstream prompt grades the file at the 60-minute deadline.
        # Only accept the pinned runtime's exact budget stop, before grading.
        if reviewed and not (
            error.get("exception_message")
            == "Agent execution timed out after 3600.0 seconds"
            and (end - start).total_seconds() >= 3600
            and end <= datetime.fromisoformat(error.get("occurred_at")) <= verify
        ):
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Incomplete or inconsistent execution timing: {file}"
        ) from exc


def verified_rewards(file: Path, trial: dict, sample: str) -> dict:
    # Harbor 0.24.0 VerifierResult only stores rewards. The upstream grader
    # writes reward.json even on grader_error, so check its report as well.
    rewards = (trial.get("verifier_result") or {}).get("rewards") or {}
    for key in (
        *METRICS,
        "reward",
        "init_f005",
        "init_f02",
        "submitted",
        "replay_success",
    ):
        value = rewards.get(key)
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"Missing or invalid {key}: {file}")
    logs = file.parent / "verifier"
    report = json.loads((logs / "report.json").read_text())
    if (
        report.get("sample_id") != sample
        or (report.get("init_replay") or {}).get("success") is not True
    ):
        raise ValueError(f"Wrong sample or failed initialization: {file}")
    if (
        rewards != json.loads((logs / "reward.json").read_text())
        or rewards["reward"] != rewards["f02"]
    ):
        raise ValueError(f"Inconsistent verifier rewards: {file}")
    status = report.get("status")
    replay = (report.get("replay") or {}).get("success")
    if status == "scored":
        hidden = report.get("hidden_views") or {}
        if (
            replay is not True
            or rewards["submitted"] != 1
            or rewards["replay_success"] != 1
        ):
            raise ValueError(f"Inconsistent replay: {file}")
        views = (report.get("secondary") or {}).get("novel_views") or {}
        if (
            hidden.get("success") is not True
            or len(hidden.get("renders") or []) != 10
            or views.get("status") != "computed"
            or len(views.get("views") or []) != 10
            or views.get("mean_silhouette_iou") != rewards["hidden_iou"]
        ):
            raise ValueError(f"Incomplete hidden views: {file}")
    else:
        # An invalid or missing model answer is an upstream zero, not a
        # verifier failure. Never infer a zero from missing artifacts.
        missing = (
            status == "not_submitted" and rewards["submitted"] == 0 and replay is None
        )
        failed = (
            status == "replay_failed" and rewards["submitted"] == 1 and replay is False
        )
        if (
            not (missing or failed)
            or rewards["replay_success"]
            or any(rewards[m] for m in METRICS)
        ):
            raise ValueError(f"Invalid grader status or scores: {file}")
    return rewards


def read_job(
    job: Path, adapted: bool, reviewed_deadlines: frozenset[Path] = frozenset()
):
    # Upstream aggregate.py expects underscores and would silently group all
    # registry-safe task names into "other". Map the two cohorts explicitly.
    names = {
        "blenderfacebench/" + ("easy-" + s.replace("_", "-") if adapted else s): s
        for s in PARITY_IDS
    }
    summary = json.loads((job / "result.json").read_text())
    stats = summary.get("stats") or {}
    if (
        not summary.get("finished_at")
        or summary.get("n_total_trials") != len(names)
        or stats.get("n_completed_trials") != len(names)
    ):
        raise ValueError(f"Unfinished or wrong-sized job: {job}")
    scores = {}
    agents = set()
    deadlines = []
    for file in sorted(job.glob("*/result.json")):
        trial = json.loads(file.read_text())
        sample = names.get(trial["task_name"])
        if sample is None or sample in scores:
            raise ValueError(f"Unexpected or duplicate task: {file}")
        agent = trial["agent_info"]
        model = (agent.get("model_info") or {}).get("name")
        if (
            (agent.get("name"), agent.get("version")) != ("codex", "0.162.1")
            or not isinstance(model, str)
            or not model.strip()
        ):
            raise ValueError(f"Expected codex@0.162.1 with a model: {file}")
        agents.add(json.dumps(agent, sort_keys=True))
        reviewed = file.parent.resolve() in reviewed_deadlines
        check_execution(file, trial, reviewed)
        scores[sample] = verified_rewards(file, trial, sample)
        if reviewed:
            deadlines.append(file.parent.resolve())
    if set(scores) != set(PARITY_IDS) or len(agents) != 1:
        raise ValueError(
            f"Expected all {len(PARITY_IDS)} tasks and one agent/model: {job}"
        )
    if stats.get("n_errored_trials") != len(deadlines):
        raise ValueError(f"Unaccounted trial errors: {job}")
    return agents.pop(), scores, deadlines


def easy_metrics(rows):
    # Match upstream aggregate.py: average per-task gains, not a ratio of means.
    # A perfect initialization has no headroom and contributes no gain.
    gains = [
        (row["f005"] - row["init_f005"]) / (1 - row["init_f005"])
        for row in rows
        if row["init_f005"] < 1
    ]
    return {
        "gain_f005": statistics.mean(gains) if gains else None,
        "beats_init": sum(g > 0 for g in gains),
    }


def summarize(runs):
    return {
        "runs": runs,
        "mean": statistics.mean(runs),
        "sem": statistics.stdev(runs) / math.sqrt(len(runs)),
    }


def compare(original, adapted, *, reviewed_deadlines=()):
    if len(original) != len(adapted) or len(original) < 2:
        raise ValueError("Provide the same number of runs per side, at least two")
    if len({p.resolve() for p in original + adapted}) != len(original + adapted):
        raise ValueError("Each run must use a different job directory")
    n = len(original)
    reviewed = frozenset(p.resolve() for p in reviewed_deadlines)
    jobs = [read_job(p, i >= n, reviewed) for i, p in enumerate(original + adapted)]
    if {p for _, _, deadlines in jobs for p in deadlines} != reviewed:
        raise ValueError("Reviewed deadline outside supplied jobs")
    if len({agent for agent, _, _ in jobs}) != 1:
        raise ValueError("Agent or model differs across runs")
    result = {"agent": json.loads(jobs[0][0]), "tasks": PARITY_IDS}
    result["reviewed_deadlines"] = {
        side: [[p.name for p in deadlines] for _, _, deadlines in group]
        for side, group in (("original", jobs[:n]), ("harbor", jobs[n:]))
    }
    per_run = [
        {
            **{m: statistics.mean(row[m] for row in rows.values()) for m in METRICS},
            **easy_metrics(rows.values()),
        }
        for _, rows, _ in jobs
    ]
    for metric in (*METRICS, "gain_f005", "beats_init"):
        runs = [row[metric] for row in per_run]
        if None in runs:
            raise ValueError(f"Undefined {metric}: no eligible tasks in a run")
        left, right = runs[:n], runs[n:]
        result[metric] = {
            "original": summarize(left),
            "harbor": summarize(right),
            "paired_run_mse": statistics.mean(
                (a - b) ** 2 for a, b in zip(left, right)
            ),
            "ranges_overlap": max(min(left), min(right)) <= min(max(left), max(right)),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, nargs="+", required=True)
    parser.add_argument("--harbor", type=Path, nargs="+", required=True)
    parser.add_argument(
        "--reviewed-deadline",
        type=Path,
        action="append",
        default=[],
        metavar="TRIAL_DIR",
        help="Only after checking trajectory and gateway logs for infrastructure failures, "
        "include this verified 3600 s budget stop (repeat per trial). By default all exceptions fail the comparison.",
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                compare(
                    args.original,
                    args.harbor,
                    reviewed_deadlines=args.reviewed_deadline,
                ),
                indent=2,
            )
        )
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
