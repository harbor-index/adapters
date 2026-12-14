"""Recompute the official EEGAgentBench metrics from Harbor job directories.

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

Trials without a verifier result are listed as left out. A trial of the parity agent
is also left out if it ended with an error: the model API kept failing, the agent
timed out, the connection to eeg-tools broke, or the server did not take the answer.
Upstream reruns failed instances and has no time limit, so these trials have to be
run again. With --parity the script stops unless exactly the parity split was
scored.

    uv run python metric.py jobs/<job-dir>                 # Harbor side
    uv run python metric.py --upstream-runs <runs.jsonl>   # original side
"""

from __future__ import annotations

import argparse
import json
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
from eegagentbench.adapter import TASKS, check_commit, fetch_upstream, parity_ids, read_jsonl  # noqa: E402

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-eegagentbench"
PARITY_AGENT = "eeg-native-agent"


def add(runs: dict[str, dict[str, dict]], task: str, sid: str, prediction) -> None:
    if sid in runs[task]:
        raise SystemExit(f"{sid} appears twice; pass one run at a time")
    runs[task][sid] = {"scenario_id": sid, "status": "completed", "prediction": prediction}


def left_out(trial: Path) -> bool:
    """True if this trial has no result that can be scored (see the module docstring)."""
    if not (trial / "result.json").exists() or not (trial / "verifier" / "result.json").exists():
        return True
    info = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    if (info.get("agent_info") or {}).get("name") != PARITY_AGENT:
        return False
    run = trial / "agent" / "eeg-native-run.json"  # only written when the upstream loop has ended
    return bool(info.get("exception_info")) or not run.exists() or json.loads(run.read_text(encoding="utf-8"))["invalid"]


def collect(job_dirs: list[Path]) -> tuple[dict[str, dict[str, dict]], list[str]]:
    """Run rows from Harbor trials (verifier/result.json), and the trials left out."""
    runs: dict[str, dict[str, dict]] = {t: {} for t in TASKS}
    missing = []
    for job in job_dirs:
        for trial in sorted(p.parent for p in job.rglob("config.json") if (p.parent / "trial.log").exists()):
            if left_out(trial):
                missing.append(trial.name)
                continue
            row = json.loads((trial / "verifier" / "result.json").read_text(encoding="utf-8"))
            add(runs, row["task_id"], row["scenario_id"], row["prediction"])
    return runs, missing


def collect_upstream(paths: list[Path]) -> tuple[dict[str, dict[str, dict]], list[str]]:
    """Run rows from upstream runs.jsonl files. Invalid rows are left out, as upstream does."""
    runs: dict[str, dict[str, dict]] = {t: {} for t in TASKS}
    missing = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("status") != "completed" or row.get("invalid"):
                missing.append(row["scenario_id"])
                continue
            add(runs, task_of(row["scenario_id"]), row["scenario_id"], row.get("prediction"))
    return runs, missing


def task_of(scenario_id: str) -> str:
    prefix = scenario_id.split("_")[1].split(":")[0]
    return {"medmcqa": "T1", "artifact": "T2", "cohort": "T4", "seizure": "T5", "sleep": "T6"}[prefix]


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


def score_task(task: str, source: Path, runs: dict[str, dict]) -> dict:
    bench = source / "benchmark"
    scenarios = load_scenarios(bench / "scenarios" / f"{task}.jsonl",
                               answer_key_path=bench / "answer_keys" / f"{task}.jsonl")
    for scenario in scenarios:
        row = runs.get(scenario.scenario_id)
        if row and not readable(task, scenario, row["prediction"]):
            row["prediction"] = {}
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


def parity_gaps(source: Path, runs: dict[str, dict[str, dict]]) -> list[str]:
    """Parity split ids without a scored run, and scored ids outside the split."""
    gaps = []
    for task in TASKS:
        keys = read_jsonl(source / "benchmark" / "answer_keys" / f"{task}.jsonl")
        wanted = set(parity_ids(task, {sid: json.loads(line)["gold"] for sid, line in keys.items()}))
        gaps += [f"missing {sid}" for sid in sorted(wanted - set(runs[task]))]
        gaps += [f"not in the split {sid}" for sid in sorted(set(runs[task]) - wanted)]
    return gaps


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("job_dirs", nargs="*", type=Path, help="Harbor job directories")
    parser.add_argument("--upstream-runs", nargs="+", type=Path, default=None,
                        help="runs.jsonl files from `eeg-bench run` instead of Harbor jobs")
    parser.add_argument("--parity", action="store_true",
                        help="fail unless exactly the parity split was scored")
    parser.add_argument("--source-dir", type=Path, default=None)
    parser.add_argument("--json", type=Path, default=None, help="also write the summary here")
    args = parser.parse_args()
    if args.source_dir:
        check_commit(args.source_dir)
    source = args.source_dir or fetch_upstream(DEFAULT_CACHE_DIR)

    runs, missing = collect_upstream(args.upstream_runs) if args.upstream_runs else collect(args.job_dirs)
    if missing:
        print(f"left out (not scored): {len(missing)}", *missing, sep="\n  ")
    if not missing and not any(runs.values()):
        parser.error("no trials found in the given paths")
    gaps = parity_gaps(source, runs) if args.parity else []
    summary = []
    for task, rows in runs.items():
        if not rows:
            continue
        try:
            summary.append(score_task(task, source, rows))
        except official.OfficialMetricError as error:
            # e.g. a subset that lacks one of the gold classes has no defined Macro-F1
            print(f"{task}  n={len(rows):<4} cannot be scored: {error}")
    for row in summary:
        print(f"{row['task']}  n={row['n']:<4} {'complete' if row['complete'] else 'subset  '}"
              f"  {row['primary_metric']} = {row['primary_score']:.4f}  {json.dumps(row['secondary'])}")
    if args.json:
        args.json.write_text(json.dumps({"scores": summary, "left_out": missing, "parity_gaps": gaps}, indent=2),
                             encoding="utf-8")
    if gaps:
        print(f"not the parity split: {len(gaps)}", *gaps, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
