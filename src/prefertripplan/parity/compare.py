"""Compare finished parity runs and draft the parity_experiment.json entry.

Reads WORK/runs/original-N/details.jsonl and WORK/runs/harbor-N/*/verifier/report.json. Both
hold the original evaluator's per-row output, and all metrics are recomputed from it here in
one place. A task without a gradable result is an error, not a zero: the comparison stops when
an episode ended in an API error without a plan, or when a Harbor trial has an exception, an
invalid reward, or a reward that differs from its report.

Usage: python parity/compare.py WORK [--output FILE]
"""

import argparse
import datetime
import json
import math
import os
import statistics
from pathlib import Path


def checks(detail: dict, group: str) -> list[bool]:
    return [v[0] for v in (detail.get(group) or {}).values() if v[0] is not None]


def outcomes(detail: dict) -> dict[str, bool]:
    commonsense = bool(detail["commonsense"]) and all(checks(detail, "commonsense"))
    # The evaluator only looks at hard constraints when commonsense allows it.
    hard = bool(detail["hard"]) and all(checks(detail, "hard"))
    preferences = all(p["passed"] for p in detail.get("preferences") or [])
    delivered = bool(detail["delivered"])
    return {
        "Final Pass Rate (incl. Preferences)": commonsense
        and hard
        and preferences
        and delivered,
        "Final Pass Rate": commonsense and hard and delivered,
        "Commonsense Constraint Macro Pass Rate": commonsense,
        "Delivery Rate": delivered,
    }


def check_episodes(run: Path, episodes: list[dict], ids: set[int]) -> None:
    """Stop when an episode has no result because the endpoint failed.

    Upstream catches the API error and returns an empty plan, which would be scored as 0. It
    appends one trajectory per attempt, so the last one of each task is the one that counts.
    """
    last = {t["id"]: t for t in episodes}
    if set(last) != ids:
        raise SystemExit(
            f"{run}: trajectories for {sorted(last)}, expected {sorted(ids)}"
        )
    for i, t in sorted(last.items()):
        if not t["submitted"] and t["stop_reason"].startswith("error:"):
            raise SystemExit(f"{run}: task {i} has no result: {t['stop_reason']}")


def check_trial(trial: Path) -> None:
    """Stop when Harbor itself does not vouch for the trial's reward."""
    result = json.loads((trial / "result.json").read_text())
    if result.get("exception_info"):
        raise SystemExit(f"{trial}: the trial ended with an exception")
    if result.get("reward_valid") is not True:
        raise SystemExit(f"{trial}: Harbor marks the reward as not valid")
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    report = json.loads((trial / "verifier" / "report.json").read_text())
    detail = report.get("detail")
    passed = bool(detail) and outcomes(detail)["Final Pass Rate (incl. Preferences)"]
    if reward is None or reward != report["reward"] or reward != int(passed):
        raise SystemExit(f"{trial}: reward {reward} does not match the verifier report")


def micro(details: dict[int, dict], rows: dict[int, dict]) -> dict[str, float]:
    """Upstream's micro pass rates of one run in percent: single checks instead of whole plans.

    The denominators are fixed by the tasks: 8 commonsense checks each, the budget plus every
    other constraint of the request, and every preference. Upstream's summary counts the same
    passes, but leaves a hard constraint out of its denominator when no plan of the same level
    and length got far enough to be checked, so on a small sample that denominator varies.
    """
    passed = {"Commonsense": 0, "Hard": 0, "Preference": 0}
    total = dict(passed)
    for i, detail in details.items():
        constraints = json.loads(rows[i]["local_constraint"])
        passed["Commonsense"] += sum(checks(detail, "commonsense"))
        passed["Hard"] += sum(checks(detail, "hard"))
        passed["Preference"] += sum(
            bool(p["passed"]) for p in detail.get("preferences") or []
        )
        total["Commonsense"] += 8
        total["Hard"] += 1 + sum(v is not None for v in constraints.values())
        total["Preference"] += len(json.loads(rows[i]["preferences_json"]))
    return {
        f"{k} Constraint Micro Pass Rate": 100 * passed[k] / total[k] for k in passed
    }


def load(run: Path, ids: set[int]) -> dict[int, dict[str, bool]]:
    return {i: outcomes(d) for i, d in read(run, ids).items()}


def read(run: Path, ids: set[int]) -> dict[int, dict]:
    """The evaluator's output for each task of a complete, valid run."""
    if run.name.startswith("original"):
        details = [json.loads(x) for x in (run / "details.jsonl").open()]
        episodes = [json.loads(x) for x in (run / "trajectories.jsonl").open()]
    else:
        trials = sorted(p.parent for p in run.glob("*/result.json"))
        for trial in trials:
            check_trial(trial)
        episodes = [
            json.loads((t / "agent" / "trajectory_upstream.json").read_text())
            for t in trials
        ]
        details = []
        for path in sorted(run.glob("*/verifier/report.json")):
            report = json.loads(path.read_text())
            # No detail means the plan was missing or crashed the evaluator: undelivered.
            number = int(path.parts[-3].split("__")[0].rsplit("-", 1)[1])
            empty = {
                "id": number,
                "delivered": False,
                "commonsense": None,
                "hard": None,
            }
            details.append(report.get("detail") or empty)
    found = {d["id"]: d for d in details}
    if set(found) != ids or len(details) != len(ids):
        raise SystemExit(f"{run} has {sorted(found)}, expected exactly {sorted(ids)}")
    check_episodes(run, episodes, ids)
    return found


def summary(rates: list[float]) -> str:
    """Mean ± sample SEM in percent, without a % sign so it reads like the raw runs."""
    text = f"{statistics.mean(rates):.2f}"
    if len(rates) > 1:
        # Sample standard error of the mean, as Harbor's parity guide defines it.
        text += f" ± {statistics.stdev(rates) / math.sqrt(len(rates)):.2f}"
    return text


def overlap(rates: dict[str, list[float]]) -> bool:
    a, b = rates["original"], rates["harbor"]
    return max(a) >= min(b) and max(b) >= min(a)


def entry_for(metric: str, rates: dict[str, list[float]]) -> dict:
    return {
        "benchmark_name": "PreferTripPlan",
        "metric": metric,
        "original": summary(rates["original"]),
        "harbor": summary(rates["harbor"]),
        "original_runs": [round(x, 6) for x in rates["original"]],
        "harbor_runs": [round(x, 6) for x in rates["harbor"]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("work", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dataset = (args.work / "dataset" / "test.jsonl").read_text(encoding="utf-8")
    rows = {r["id"]: r for r in map(json.loads, dataset.splitlines())}
    ids = set(rows)
    details = {
        side: [read(p, ids) for p in sorted((args.work / "runs").glob(f"{side}-*"))]
        for side in ("original", "harbor")
    }
    runs = {
        side: [{i: outcomes(d) for i, d in run.items()} for run in done]
        for side, done in details.items()
    }
    if len(runs["original"]) != len(runs["harbor"]) or not runs["harbor"]:
        raise SystemExit("both sides need the same, non-zero number of runs")

    metrics = []
    for metric in next(iter(runs["harbor"][0].values())):
        rates = {
            side: [100 * statistics.mean(r[i][metric] for i in ids) for r in done]
            for side, done in runs.items()
        }
        per_task = {
            side: {i: statistics.mean(r[i][metric] for r in done) for i in ids}
            for side, done in runs.items()
        }
        mse = statistics.mean(
            (per_task["original"][i] - per_task["harbor"][i]) ** 2 for i in ids
        )
        metrics.append(entry_for(metric, rates))
        print(
            f"{metric}: original {summary(rates['original'])}, "
            f"harbor {summary(rates['harbor'])}, "
            f"ranges {'overlap' if overlap(rates) else 'DO NOT overlap'}, "
            f"per-task MSE {mse:.4f}, "
            f"squared difference of means {(statistics.mean(rates['original']) / 100 - statistics.mean(rates['harbor']) / 100) ** 2:.5f}"
        )
    shares = {side: [micro(d, rows) for d in done] for side, done in details.items()}
    for metric in shares["harbor"][0]:
        rates = {side: [s[metric] for s in done] for side, done in shares.items()}
        metrics.append(entry_for(metric, rates))
        print(
            f"{metric}: original {summary(rates['original'])}, "
            f"harbor {summary(rates['harbor'])}, "
            f"ranges {'overlap' if overlap(rates) else 'DO NOT overlap'}"
        )
    if args.output:
        entry = {
            "adapter_name": "prefertripplan",
            "agent": "prefertripplan-agentic@2cc9995",
            "model": os.environ.get("PTP_MODEL", "FILL IN"),
            "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
            "adapted_benchmark_size": 217,
            "parity_benchmark_size": len(ids),
            "number_of_runs": len(runs["harbor"]),
            "notes": "FILL IN",
            "original_parity_repo": "https://github.com/UKPLab/arxiv2026-prefertripplan",
            "adapter_pr": [],
            "dataset_pr": [],
            "parity_pr": [],
            "metrics": metrics,
        }
        args.output.write_text(json.dumps([entry], indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
