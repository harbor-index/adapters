"""Recompute the official EEGAgentBench metrics from Harbor jobs or upstream runs.

Each trial's verifier/result.json holds the scenario id and the prediction. This
script turns them into the rows that eeg_agent_bench/reporting/official.py reads and
scores them with that code:

- a complete task (38 / 300 / 69 / 280 / 197 instances) goes through
  official.aggregate_task unchanged;
- a subset (such as the parity split) uses the same official helpers without the
  completeness check. For T5 that check also requires 140 positive and 140 negative
  records, so the subset path calls the same per-record scoring and subject
  averaging directly.

A prediction that makes the upstream scorer raise counts as empty, on both sides.

An attempt is invalid if it has no scorable result. Upstream marks a run invalid
when the model API fails or the scenario raises an error. On the Harbor side a trial of the parity
agent is also invalid if it ended with an error: the agent timed out, eeg-tools
failed, or the server did not take the answer. Trials of other agents are invalid
only without a verifier result.

Parity rule, the same on both sides: in each run, an invalid task is run again at
most twice. A task that is still invalid after three attempts in any run is
dropped from every run on both sides and listed. --parity reports per run how
many tasks were attempted, valid, rerun and dropped, scores the split without the
dropped tasks, and stops with a list of tasks to rerun if a task that was not
dropped is missing or invalid with attempts left.

    uv run python metric.py jobs/<job-dir> [...]           # Harbor side, any agent
    uv run python metric.py --upstream-runs <runs.jsonl>   # original side
    uv run python metric.py --parity \\
        --harbor-run ../../jobs/parity-run1 ../../jobs/parity-run1-rerun1 --harbor-run ... \\
        --original-run parity-upstream/run1/*/runs.jsonl --original-run ...
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from eeg_agent_bench.core.scenario import load_scenarios
from eeg_agent_bench.evaluators.event_based_f1 import (
    DEFAULT_EVENT_BASED_PARAMETERS,
    aggregate_event_based_metrics,
    score_event_based_record,
)
from eeg_agent_bench.evaluators import seizure_event
from eeg_agent_bench.evaluators.hypnogram_metrics import HypnogramMacroF1Evaluator
from eeg_agent_bench.reporting import official

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from eegagentbench.adapter import (  # noqa: E402
    TASKS, check_commit, fetch_upstream, parity_ids, read_jsonl, task_name,
)

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-eegagentbench"
PARITY_AGENT = "eeg-native-agent"
MAX_ATTEMPTS = 3  # the first attempt and at most two reruns


def task_of(scenario_id: str) -> str:
    prefix = scenario_id.split("_")[1].split(":")[0]
    return {"medmcqa": "T1", "artifact": "T2", "cohort": "T4", "seizure": "T5", "sleep": "T6"}[prefix]


# ── attempts ─────────────────────────────────────────────────────────────
# An attempt is (scenario_id, prediction or None). None means invalid.

def harbor_attempts(job_dirs: list[Path], names: dict[str, str]) -> list[tuple[str, dict | None]]:
    """Attempts from Harbor trials, in the order of the job directories given."""
    attempts = []
    for job in job_dirs:
        trials = sorted(p.parent for p in job.rglob("config.json") if (p.parent / "trial.log").exists())
        if not trials and not job.is_dir():
            raise SystemExit(f"{job} is not a directory")
        for trial in trials:
            config = json.loads((trial / "config.json").read_text(encoding="utf-8"))
            name = Path(config["task"]["path"]).name
            if name not in names:
                raise SystemExit(f"{trial}: task {name} is not one of the generated EEGAgentBench tasks")
            attempts.append((names[name], harbor_prediction(trial)))
    return attempts


def harbor_prediction(trial: Path) -> dict | None:
    """The scored prediction of a trial, or None if the attempt is invalid."""
    verifier = trial / "verifier" / "result.json"
    if not (trial / "result.json").exists() or not verifier.exists():
        return None
    info = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    if (info.get("agent_info") or {}).get("name") == PARITY_AGENT:
        run = trial / "agent" / "eeg-native-run.json"  # only written when the upstream loop has ended
        if info.get("exception_info") or not run.exists() or json.loads(run.read_text(encoding="utf-8"))["invalid"]:
            return None
    return {"prediction": json.loads(verifier.read_text(encoding="utf-8"))["prediction"]}


def upstream_attempts(paths: list[Path]) -> list[tuple[str, dict | None]]:
    """Attempts from upstream runs.jsonl files. --resume-dir appends reruns to the same file."""
    attempts = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            valid = row.get("status") == "completed" and not row.get("invalid")
            attempts.append((row["scenario_id"], {"prediction": row.get("prediction")} if valid else None))
    return attempts


def tally(attempts: list[tuple[str, dict | None]], label: str = "") -> dict[str, dict]:
    """Per scenario: the attempts counted (at most three) and the first valid prediction."""
    tasks: dict[str, dict] = {}
    for sid, result in attempts:
        entry = tasks.setdefault(sid, {"attempts": 0, "ignored": 0, "result": None})
        if entry["result"] is not None:
            raise SystemExit(f"{label + ': ' if label else ''}{sid} was run again after it had a valid result; "
                             "pass each attempt once")
        if entry["attempts"] == MAX_ATTEMPTS:
            entry["ignored"] += 1  # beyond the rerun cap
            continue
        entry["attempts"] += 1
        entry["result"] = result
    return tasks


# ── scoring ──────────────────────────────────────────────────────────────

def subset_t5(scenarios, runs) -> dict:
    records = []
    for scenario in scenarios:
        prediction = runs[scenario.scenario_id].get("prediction") or {}
        record = score_event_based_record(
            scenario.gold_private.get("seizure_events", []),
            prediction.get("seizure_events", []) if isinstance(prediction, dict) else [],
            float(scenario.records[0].metadata["duration_sec"]),
            DEFAULT_EVENT_BASED_PARAMETERS,
        )
        records.append({"subject_id": official._subject_id(scenario), **record})
    average = aggregate_event_based_metrics(records)["subject_average"]
    return {"n": len(scenarios), "n_subjects": average["n_subjects"],
            "event_f1": average["event_based_f1"] or 0.0,
            "sensitivity": average["sensitivity"], "precision": average["precision"]}


def readable(task: str, scenario, prediction) -> bool:
    """False if the upstream scorer raises on this prediction."""
    if not isinstance(prediction, dict):
        return True  # the official code already treats this as empty
    try:
        if task == "T5":
            score_event_based_record([], prediction.get("seizure_events", []),
                                     float(scenario.records[0].metadata["duration_sec"]),
                                     DEFAULT_EVENT_BASED_PARAMETERS)
            seizure_event._parse_events(prediction.get("seizure_events", []))
        elif task == "T6":
            HypnogramMacroF1Evaluator().evaluate(scenario, prediction)
        return True
    except Exception:
        return False


def load_task(source: Path, task: str):
    bench = source / "benchmark"
    return load_scenarios(bench / "scenarios" / f"{task}.jsonl",
                          answer_key_path=bench / "answer_keys" / f"{task}.jsonl")


def score_task(task: str, scenarios, predictions: dict[str, object]) -> dict:
    """Official score of one task type from {scenario_id: prediction}."""
    runs = {}
    for scenario in scenarios:
        if scenario.scenario_id in predictions:
            prediction = predictions[scenario.scenario_id]
            if not readable(task, scenario, prediction):
                prediction = {}
            runs[scenario.scenario_id] = {"scenario_id": scenario.scenario_id, "status": "completed",
                                          "prediction": prediction}
    if len(runs) == official.EXPECTED_COUNTS[task]:
        summary = official.aggregate_task(scenarios, runs.values())
        metrics = summary["metrics"]
        return {"task": task, "complete": True, "n": len(runs),
                "primary_metric": summary["primary_metric"], "primary_score": summary["primary_score"],
                "secondary": {k: metrics[k] for k in ("accuracy", "dice_s", "cohen_kappa") if k in metrics}}
    subset = [s for s in scenarios if s.scenario_id in runs]
    if task == "T1":
        metrics = official._aggregate_t1(subset, runs)
        primary, secondary = metrics["accuracy"], {}
    elif task in ("T2", "T4"):
        metrics = official._aggregate_classification(task, subset, runs)
        primary, secondary = metrics["macro_f1"], {"accuracy": metrics["accuracy"]}
    elif task == "T5":
        metrics = subset_t5(subset, runs)
        primary, secondary = metrics["event_f1"], {"n_subjects": metrics["n_subjects"]}
    else:
        metrics = official._aggregate_t6(subset, runs)
        primary, secondary = metrics["macro_f1"], {"cohen_kappa": metrics["cohen_kappa"]}
    return {"task": task, "complete": False, "n": len(runs),
            "primary_metric": official.PRIMARY_METRIC[task], "primary_score": primary,
            "secondary": secondary}


def score_all(scenarios: dict, predictions: dict[str, object]) -> list[dict]:
    """Scores per task type for the types that have predictions."""
    summary = []
    for task in TASKS:
        part = {sid: p for sid, p in predictions.items() if task_of(sid) == task}
        if not part:
            continue
        try:
            summary.append(score_task(task, scenarios[task], part))
        except official.OfficialMetricError as error:
            # e.g. a subset that lacks one of the gold classes has no defined Macro-F1
            summary.append({"task": task, "n": len(part), "error": str(error)})
    return summary


def print_scores(summary: list[dict], indent: str = "") -> None:
    for row in summary:
        if "error" in row:
            print(f"{indent}{row['task']}  n={row['n']:<4} cannot be scored: {row['error']}")
        else:
            print(f"{indent}{row['task']}  n={row['n']:<4} {'complete' if row['complete'] else 'subset  '}"
                  f"  {row['primary_metric']} = {row['primary_score']:.4f}  {json.dumps(row['secondary'])}")


def mean_sem(values: list[float]) -> tuple[float, float | None]:
    mean = sum(values) / len(values)
    if len(values) < 2:
        return mean, None
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return mean, math.sqrt(variance / len(values))


# ── modes ────────────────────────────────────────────────────────────────

def single(attempts, scenarios, json_path: Path | None) -> None:
    tasks = tally(attempts)
    if not tasks:
        raise SystemExit("no trials found in the given paths")
    invalid = sorted(sid for sid, t in tasks.items() if t["result"] is None)
    if invalid:
        print(f"left out (no valid attempt): {len(invalid)}", *invalid, sep="\n  ")
    predictions = {sid: t["result"]["prediction"] for sid, t in tasks.items() if t["result"] is not None}
    summary = score_all(scenarios, predictions)
    print_scores(summary)
    if json_path:
        json_path.write_text(json.dumps({"scores": summary, "left_out": invalid}, indent=2), encoding="utf-8")


def named(sid: str) -> str:
    return f"{task_name(sid, task_of(sid))} ({sid})"


def parity(runs: dict[str, list[list]], split: set[str], scenarios, json_path: Path | None) -> None:
    """runs: side -> one list of attempts per run."""
    tallies = {side: [tally(a, f"{side} run {k}") for k, a in enumerate(side_runs, 1)]
               for side, side_runs in runs.items()}
    dropped = {sid for side_tallies in tallies.values() for tasks in side_tallies for sid in split
               if sid in tasks and tasks[sid]["result"] is None and tasks[sid]["attempts"] == MAX_ATTEMPTS}
    kept = split - dropped
    rerun_needed, outside = [], []
    for side, side_tallies in tallies.items():
        for k, tasks in enumerate(side_tallies, 1):
            outside += [f"{side} run {k}: {named(sid)}" for sid in sorted(set(tasks) - split)]
            for sid in sorted(kept):  # a dropped task is not asked for again
                entry = tasks.get(sid)
                if entry is None:
                    rerun_needed.append(f"{side} run {k}: {named(sid)} (never attempted)")
                elif entry["result"] is None:
                    rerun_needed.append(f"{side} run {k}: {named(sid)} "
                                        f"(invalid, attempt {entry['attempts']} of {MAX_ATTEMPTS})")

    report = {"split": len(split), "dropped": sorted(dropped), "scored": len(kept), "runs": {}, "scores": {}}
    print(f"parity split: {len(split)} tasks, dropped: {len(dropped)}, scored: {len(kept)}")
    for sid in sorted(dropped):
        print(f"  dropped {named(sid)}")
    for side, side_tallies in tallies.items():
        report["runs"][side] = []
        for k, tasks in enumerate(side_tallies, 1):
            counts = {
                "attempted": sum(sid in tasks for sid in split),
                "valid": sum(sid in tasks and tasks[sid]["result"] is not None for sid in split),
                "reruns": sum(tasks[sid]["attempts"] - 1 for sid in split if sid in tasks),
                "dropped_here": sum(sid in tasks and tasks[sid]["result"] is None
                                    and tasks[sid]["attempts"] == MAX_ATTEMPTS for sid in split),
                "attempts_over_cap_ignored": sum(t["ignored"] for t in tasks.values()),
            }
            report["runs"][side].append(counts)
            print(f"{side} run {k}: " + ", ".join(f"{key} {value}" for key, value in counts.items()))

    if outside:
        print(f"not in the parity split: {len(outside)}", *outside, sep="\n  ")
    if rerun_needed:
        print(f"still to run: {len(rerun_needed)}", *rerun_needed, sep="\n  ")
    if outside or rerun_needed:
        if json_path:
            json_path.write_text(json.dumps({**report, "not_in_split": outside, "still_to_run": rerun_needed},
                                            indent=2), encoding="utf-8")
        sys.exit(1)

    per_run = {side: [] for side in tallies}
    for side, side_tallies in tallies.items():
        for k, tasks in enumerate(side_tallies, 1):
            predictions = {sid: tasks[sid]["result"]["prediction"] for sid in kept}
            summary = score_all(scenarios, predictions)
            per_run[side].append(summary)
            print(f"{side} run {k}, {len(kept)} tasks:")
            print_scores(summary, "  ")
    report["per_run"] = per_run

    print("mean ± sample SEM over runs, and whether the ranges of the two sides overlap:")
    for task in TASKS:
        rows = [row for summaries in per_run.values() for summary in summaries for row in summary
                if row["task"] == task]
        if not rows:
            continue
        errors = [row["error"] for row in rows if "error" in row]
        if errors:
            # e.g. the drops removed every task of one class, so the Macro-F1 is undefined
            report.setdefault("not_scored", {})[task] = errors[0]
            print(f"  {task}  not scored after the drops: {errors[0]}")
            continue
        values = {side: [row["primary_score"] for summary in summaries for row in summary if row["task"] == task]
                  for side, summaries in per_run.items()}
        cells = []
        for side, vals in values.items():
            mean, sem = mean_sem(vals)
            cells.append(f"{side} {mean:.4f} ± {sem:.4f}" if sem is not None else f"{side} {mean:.4f} (1 run)")
        overlap = None
        if len(values) == 2:
            ranges = [(min(v), max(v)) for v in values.values()]
            overlap = max(lo for lo, _ in ranges) <= min(hi for _, hi in ranges)
        report["scores"][task] = {side: {"runs": vals, "mean": mean_sem(vals)[0], "sem": mean_sem(vals)[1]}
                                  for side, vals in values.items()}
        report["scores"][task]["ranges_overlap"] = overlap
        shown = "needs both sides" if overlap is None else ("yes" if overlap else "no")
        print(f"  {task}  " + "   ".join(cells) + f"   overlap: {shown}")
    if json_path:
        json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("job_dirs", nargs="*", type=Path, help="Harbor job directories")
    parser.add_argument("--upstream-runs", nargs="+", type=Path, default=None,
                        help="runs.jsonl files from `eeg-bench run` instead of Harbor jobs")
    parser.add_argument("--parity", action="store_true",
                        help="score the parity split with the rerun and drop rule")
    parser.add_argument("--harbor-run", nargs="+", type=Path, action="append", default=[],
                        help="with --parity: the job directories of one Harbor run, reruns after the first")
    parser.add_argument("--original-run", nargs="+", type=Path, action="append", default=[],
                        help="with --parity: the runs.jsonl files of one run of the original side")
    parser.add_argument("--source-dir", type=Path, default=None)
    parser.add_argument("--json", type=Path, default=None, help="also write the summary here")
    args = parser.parse_args()
    if args.parity and (args.job_dirs or args.upstream_runs or not (args.harbor_run or args.original_run)):
        parser.error("--parity takes --harbor-run and --original-run, once per run")
    if not args.parity and (args.harbor_run or args.original_run):
        parser.error("--harbor-run and --original-run need --parity")
    if not args.parity and not (args.job_dirs or args.upstream_runs):
        parser.error("give Harbor job directories, --upstream-runs or --parity")
    if args.source_dir:
        check_commit(args.source_dir)
    source = args.source_dir or fetch_upstream(DEFAULT_CACHE_DIR)
    scenarios = {task: load_task(source, task) for task in TASKS}
    names = {task_name(s.scenario_id, task): s.scenario_id for task in TASKS for s in scenarios[task]}

    if not args.parity:
        attempts = upstream_attempts(args.upstream_runs) if args.upstream_runs else harbor_attempts(args.job_dirs, names)
        single(attempts, scenarios, args.json)
        return

    split = set()
    for task in TASKS:
        keys = read_jsonl(source / "benchmark" / "answer_keys" / f"{task}.jsonl")
        split |= set(parity_ids(task, {sid: json.loads(line)["gold"] for sid, line in keys.items()}))
    runs = {}
    if args.original_run:
        runs["original"] = [upstream_attempts(paths) for paths in args.original_run]
    if args.harbor_run:
        runs["harbor"] = [harbor_attempts(dirs, names) for dirs in args.harbor_run]
    if len(runs) < 2:
        print("only one side given: tasks dropped on the other side are not known")
    parity(runs, split, scenarios, args.json)


if __name__ == "__main__":
    main()
