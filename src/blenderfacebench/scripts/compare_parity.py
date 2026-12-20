"""Compare complete, paired Harbor jobs without treating missing trials as zero."""

import argparse
import hashlib
import json
import math
import re
import statistics
from datetime import datetime
from pathlib import Path

from blenderfacebench.adapter import PARITY_IDS
from blenderfacebench.validation import validate_grade

METRICS = ("f005", "f02", "hidden_iou")


def check_agent_termination(file: Path, message: str) -> None:
    # Corroborate the human review. Neither a signal number nor a command
    # alone establishes causation; never infer eligibility automatically.
    if not re.match(r"Command failed \(exit (137|143)\):", message):
        raise ValueError(f"Unexpected agent exit: {file}")
    steps = json.loads((file.parent / "agent/trajectory.json").read_text())["steps"]
    calls = (
        steps[-1].get("tool_calls")
        if steps and steps[-1].get("source") == "agent"
        else None
    )
    if not calls or calls[-1].get("function_name") != "exec_command":
        raise ValueError(f"Missing final agent command: {file}")
    command = calls[-1].get("arguments", {}).get("cmd", "")
    if not re.search(r"\b(?:kill|pkill|killall)\b", command):
        raise ValueError(f"Missing process termination command: {file}")
    report = json.loads((file.parent / "verifier/report.json").read_text())
    artifact = file.parent / "artifacts/app/submission/solution.py"
    if artifact.is_file():
        with artifact.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != report.get(
                "submission_sha256"
            ):
                raise ValueError(f"Submission hash mismatch: {file}")
    elif report.get("status") != "not_submitted" or report.get("submission_sha256"):
        raise ValueError(f"Missing submission artifact: {file}")


def check_execution(
    file: Path, trial: dict, reviewed: bool, *, terminated: bool = False
) -> None:
    # Harbor 0.24.0 records finish times even on failure. Timestamps alone
    # cannot distinguish a normal budget stop from an infrastructure error.
    if "exception_info" not in trial:
        raise ValueError(f"Missing exception state: {file}")
    error = trial["exception_info"]
    if reviewed and terminated:
        raise ValueError(f"Conflicting reviews: {file}")
    expected = None
    if reviewed:
        expected = "AgentTimeoutError"
    elif terminated:
        expected = "NonZeroAgentExitCodeError"
    if error is not None or expected is not None:
        if (
            not expected
            or not isinstance(error, dict)
            or error.get("exception_type") != expected
        ):
            raise ValueError(f"Trial exception or mismatched review: {file}")
        if terminated:
            check_agent_termination(file, error.get("exception_message") or "")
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
        if (reviewed or terminated) and not end <= datetime.fromisoformat(
            error.get("occurred_at")
        ) <= verify:
            raise ValueError
        if terminated and (end - start).total_seconds() >= 3600:
            raise ValueError
        if reviewed and not (
            error.get("exception_message")
            == "Agent execution timed out after 3600.0 seconds"
            and (end - start).total_seconds() >= 3600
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
    logs = file.parent / "verifier"
    report = json.loads((logs / "report.json").read_text())
    if report.get("sample_id") != sample:
        raise ValueError(f"Wrong sample: {file}")
    if rewards != json.loads((logs / "reward.json").read_text()):
        raise ValueError(f"Inconsistent verifier rewards: {file}")
    try:
        validate_grade(report, rewards, easy=True)
    except ValueError as exc:
        raise ValueError(f"{exc}: {file}") from exc
    return rewards


def read_job(
    job: Path,
    adapted: bool,
    reviewed_deadlines: frozenset[Path] = frozenset(),
    reviewed_terminations: frozenset[Path] = frozenset(),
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
    terminations = []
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
        terminated = file.parent.resolve() in reviewed_terminations
        check_execution(file, trial, reviewed, terminated=terminated)
        scores[sample] = verified_rewards(file, trial, sample)
        if reviewed:
            deadlines.append(file.parent.resolve())
        if terminated:
            terminations.append(file.parent.resolve())
    if set(scores) != set(PARITY_IDS) or len(agents) != 1:
        raise ValueError(
            f"Expected all {len(PARITY_IDS)} tasks and one agent/model: {job}"
        )
    if stats.get("n_errored_trials") != len(deadlines) + len(terminations):
        raise ValueError(f"Unaccounted trial errors: {job}")
    return agents.pop(), scores, deadlines, terminations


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


def compare(original, adapted, *, reviewed_deadlines=(), reviewed_terminations=()):
    if len(original) != len(adapted) or len(original) < 2:
        raise ValueError("Provide the same number of runs per side, at least two")
    if len({p.resolve() for p in original + adapted}) != len(original + adapted):
        raise ValueError("Each run must use a different job directory")
    n = len(original)
    reviewed = frozenset(p.resolve() for p in reviewed_deadlines)
    terminated = frozenset(p.resolve() for p in reviewed_terminations)
    jobs = [
        read_job(p, i >= n, reviewed, terminated)
        for i, p in enumerate(original + adapted)
    ]
    if len({job[0] for job in jobs}) != 1:
        raise ValueError("Agent or model differs across runs")
    result = {"agent": json.loads(jobs[0][0]), "tasks": PARITY_IDS}
    for label, index, paths in (
        ("reviewed_deadlines", 2, reviewed),
        ("reviewed_agent_terminations", 3, terminated),
    ):
        if {p for job in jobs for p in job[index]} != paths:
            raise ValueError(f"{label} outside supplied jobs")
        result[label] = {
            side: [[p.name for p in job[index]] for job in group]
            for side, group in (("original", jobs[:n]), ("harbor", jobs[n:]))
        }
    per_run = [
        {
            **{m: statistics.mean(row[m] for row in rows.values()) for m in METRICS},
            **easy_metrics(rows.values()),
        }
        for _, rows, _, _ in jobs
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
    parser.add_argument(
        "--reviewed-agent-termination",
        type=Path,
        action="append",
        default=[],
        metavar="TRIAL_DIR",
        help="Only after reviewing the final command, exit, gateway and runtime logs for an agent-caused stop, "
        "score its session-end artifact without retry. Never use for suspected infrastructure failures or OOM.",
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                compare(
                    args.original,
                    args.harbor,
                    reviewed_deadlines=args.reviewed_deadline,
                    reviewed_terminations=args.reviewed_agent_termination,
                ),
                indent=2,
            )
        )
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
