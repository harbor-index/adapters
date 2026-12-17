"""Compare original and Harbor parity runs (Exact-optimality %, mean +/- sample SEM).

    python parity/summarize.py \\
        --original results/original-run1 results/original-run2 results/original-run3 \\
        --harbor jobs/algoworlds-parity-run1 jobs/algoworlds-parity-run2 jobs/algoworlds-parity-run3

``--original`` dirs must already hold ``parity-score.json`` (score_original.py).
``--harbor`` dirs are Harbor job directories; each trial's score is its verifier
``reward.json``. Standard library only.

A run is reported as incomplete when it does not cover the parity subset
exactly once, or has infrastructure errors: upstream status
``infrastructure_error``; on the Harbor side, a trial with an exception
(including an agent timeout), without a completed agent summary, or without a
verifier result. Upstream refuses to score such a run, so fix and
rerun it rather than reporting it.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = set(
    subprocess.run(
        [sys.executable, str(HERE / "parity_worlds.py")], check=True, capture_output=True, text=True
    ).stdout.split()
)


def original_run(run_dir: Path) -> tuple[float | None, list[str]]:
    score = json.loads((run_dir / "parity-score.json").read_text(encoding="utf-8"))
    problems = [f"infrastructure error: {w}" for w in score["infrastructure_errors"]]
    problems += [f"no result (upstream crashed): {w}" for w in score.get("missing_worlds", [])]
    problems += [f"more than one result: {w}" for w in score.get("duplicate_worlds", [])]
    problems += [f"result for an unselected world: {w}" for w in score.get("unexpected_worlds", [])]
    worlds = set(score["worlds"]) | set(score["infrastructure_errors"])
    if worlds != EXPECTED:
        problems.append(f"covers {len(worlds & EXPECTED)}/{len(EXPECTED)} parity worlds")
    return score["exact_optimality_percent"], problems


def harbor_run(job_dir: Path) -> tuple[float | None, list[str]]:
    rewards: dict[str, int] = {}
    problems: list[str] = []
    for trial in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        world_file = trial / "verifier" / "world_result.json"
        reward_file = trial / "verifier" / "reward.json"
        if not reward_file.is_file() or not world_file.is_file():
            problems.append(f"no verifier result: {trial.name}")
            continue
        world_id = json.loads(world_file.read_text(encoding="utf-8"))["algorithmic_world_id"]
        if world_id in rewards:
            problems.append(f"duplicate trial for {world_id}")
        rewards[world_id] = int(json.loads(reward_file.read_text(encoding="utf-8"))["exact_optimality"])
        # Harbor still grades a trial whose agent timed out or crashed, which
        # would score it 0. Upstream has no wall-clock cap and never scores an
        # infrastructure error, so such trials make the run incomplete.
        trial_result = trial / "result.json"
        if trial_result.is_file():
            exception = json.loads(trial_result.read_text(encoding="utf-8")).get("exception_info")
            if exception:
                kind = exception.get("exception_type", "exception") if isinstance(exception, dict) else "exception"
                problems.append(f"{kind}: {world_id}")
        summary = trial / "agent" / "algoworlds-llm-agent-summary.json"
        if not summary.is_file():
            problems.append(f"no agent summary: {world_id}")
        else:
            status = json.loads(summary.read_text(encoding="utf-8")).get("status")
            if status != "completed":
                problems.append(f"agent status {status!r}: {world_id}")
    if set(rewards) != EXPECTED:
        problems.append(f"covers {len(set(rewards) & EXPECTED)}/{len(EXPECTED)} parity worlds")
    percent = 100 * sum(rewards.values()) / len(rewards) if rewards else None
    return percent, problems


def mean_sem(values: list[float]) -> tuple[float, float | None]:
    mean = statistics.fmean(values)
    sem = statistics.stdev(values) / math.sqrt(len(values)) if len(values) >= 2 else None
    return mean, sem


def side(name: str, dirs: list[Path], reader) -> list[float] | None:
    values, ok = [], True
    print(f"{name}:")
    for d in dirs:
        percent, problems = reader(d)
        flag = "" if not problems else "  INCOMPLETE: " + "; ".join(problems)
        print(f"  {d}: {percent if percent is None else round(percent, 2)}%{flag}")
        if problems or percent is None:
            ok = False
        else:
            values.append(round(percent, 2))
    return values if ok else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--original", nargs="+", type=Path, required=True)
    parser.add_argument("--harbor", nargs="+", type=Path, required=True)
    args = parser.parse_args()

    original = side("original", args.original, original_run)
    harbor = side("harbor", args.harbor, harbor_run)
    if original is None or harbor is None:
        print("\nSome runs are incomplete; rerun them before reporting parity.")
        return 1

    report = {}
    for name, values in (("original", original), ("harbor", harbor)):
        mean, sem = mean_sem(values)
        report[name] = values
        report[name + "_str"] = f"{mean:.2f} ± {sem:.2f}" if sem is not None else f"{mean:.2f} (n=1, SEM undefined)"
    overlap = max(min(original), min(harbor)) <= min(max(original), max(harbor))
    print(f"\noriginal: {report['original_str']}   harbor: {report['harbor_str']}")
    print(f"run ranges overlap: {overlap}")
    print("\nparity_experiment.json metric fields:")
    print(json.dumps({
        "benchmark_name": "AlgoWorlds",
        "metric": "exact_optimality_percent",
        "original": report["original_str"],
        "harbor": report["harbor_str"],
        "original_runs": original,
        "harbor_runs": harbor,
    }, ensure_ascii=False, indent=2))
    return 0 if overlap else 2


if __name__ == "__main__":
    sys.exit(main())
