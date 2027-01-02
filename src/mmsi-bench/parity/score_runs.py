"""Score both sides' parity runs with one rule for failed calls.

A question is a failed call when no answer came back: on the original side,
the harness recorded its fail message; on the Harbor side, the trial ended
with an error, has no valid reward, or is missing. A rerun fills in the
questions that failed before it, and the first answer for a question is kept.
Every run is then scored on the questions answered in all runs on both sides,
and the questions left out are listed.

Give one argument per run; join a run's files with commas, the first run
before its reruns:

    python parity/score_runs.py --subset src/mmsi_bench/parity_subset.txt \\
        --original o1/predictions.jsonl,o1-rerun/predictions.jsonl o2/predictions.jsonl o3/predictions.jsonl \\
        --harbor jobs/h1 jobs/h2,jobs/h2-rerun jobs/h3 --json parity-summary.json

Original-side files are the predictions.jsonl that original_subset.py writes;
Harbor-side arguments are job directories. --per-question writes a CSV with
each run's score and failed-call flag for every subset question.
"""

import argparse
import csv
import json
import math
import re
from pathlib import Path

TASK_NAME = re.compile(r"mmsi-bench-(\d+)$")

# index -> (answered, score)
Results = dict[int, tuple[bool, float]]


def load_original(path: Path) -> Results:
    results = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            index = int(row["index"])
            if index in results:
                raise ValueError(f"{path} has more than one row for question {index}")
            results[index] = (not row["failed"], float(row["score"]))
    return results


def load_harbor(job_dir: Path) -> Results:
    results = {}
    for result_path in sorted(Path(job_dir).glob("*/result.json")):
        trial = json.loads(result_path.read_text(encoding="utf-8"))
        match = TASK_NAME.search(trial.get("task_name") or "")
        if match is None:
            continue
        index = int(match.group(1))
        if index in results:
            raise ValueError(f"{job_dir} has more than one trial for mmsi-bench-{index}")
        reward = ((trial.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        answered = trial.get("exception_info") is None and trial.get("reward_valid") is True and reward is not None
        results[index] = (answered, float(reward) if answered else 0.0)
    return results


def merge(sources: list[Results], subset: list[int]) -> Results:
    """The first answer for each subset question; failed if no source answered it."""
    merged = {}
    for index in subset:
        merged[index] = next((r[index] for r in sources if r.get(index, (False,))[0]), (False, 0.0))
    return merged


def mean_sem(xs: list[float]) -> tuple[float, float | None]:
    mean = sum(xs) / len(xs)
    if len(xs) < 2:
        return mean, None
    return mean, math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) * (len(xs) - 1)))


def ranges_overlap(a: list[float], b: list[float]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def fmt(xs: list[float]) -> str:
    mean, sem = mean_sem(xs)
    return f"{mean:.2f}" + (f" ± {sem:.2f}" if sem is not None else "")


def load_runs(original: list[list[str]], harbor: list[list[str]], subset: list[int]) -> tuple[list[Results], list[Results]]:
    """Each side's runs, every run merged over its files (first run, then reruns)."""
    repeated = sorted({i for i in subset if subset.count(i) > 1})
    if repeated:
        raise ValueError(f"the subset lists questions more than once: {repeated}")
    return ([merge([load_original(Path(p)) for p in run], subset) for run in original],
            [merge([load_harbor(Path(p)) for p in run], subset) for run in harbor])


def scored_questions(runs: list[Results], subset: list[int]) -> list[int]:
    """The subset questions answered in every run."""
    return [i for i in subset if all(run[i][0] for run in runs)]


def summarize(original: list[list[str]], harbor: list[list[str]], subset: list[int]) -> dict:
    """original and harbor: for each run, its result files in order (first run, then reruns)."""
    orig_runs, harbor_runs = load_runs(original, harbor, subset)
    scored = scored_questions(orig_runs + harbor_runs, subset)

    def accuracy(run: Results) -> float:
        return round(100 * sum(run[i][1] for i in scored) / len(scored), 4) if scored else float("nan")

    o_acc, h_acc = [accuracy(r) for r in orig_runs], [accuracy(r) for r in harbor_runs]
    return {
        "subset_size": len(subset),
        "scored_questions": len(scored),
        "left_out": sorted(set(subset) - set(scored)),
        "original_failed": [sum(not ok for ok, _ in r.values()) for r in orig_runs],
        "harbor_failed": [sum(not ok for ok, _ in r.values()) for r in harbor_runs],
        "original_runs": o_acc,
        "harbor_runs": h_acc,
        "original": fmt(o_acc),
        "harbor": fmt(h_acc),
        "ranges_overlap": ranges_overlap(o_acc, h_acc),
    }


def write_per_question(path: Path, original: list[list[str]], harbor: list[list[str]], subset: list[int]) -> None:
    """One row per subset question: each run's score and failed-call flag, and whether it is scored."""
    orig_runs, harbor_runs = load_runs(original, harbor, subset)
    scored = set(scored_questions(orig_runs + harbor_runs, subset))
    sides = [("original", orig_runs), ("harbor", harbor_runs)]
    header = ["index"]
    for side, runs in sides:
        for n in range(1, len(runs) + 1):
            header += [f"{side}_{n}_score", f"{side}_{n}_failed"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header + ["scored"])
        for i in subset:
            row = [i]
            for _, runs in sides:
                for run in runs:
                    answered, score = run[i]
                    row += [f"{score:g}", int(not answered)]
            writer.writerow(row + [int(i in scored)])


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--subset", type=Path, required=True, help="question indices, one per line")
    parser.add_argument("--original", nargs="+", required=True, help="per run: predictions.jsonl files, comma-joined")
    parser.add_argument("--harbor", nargs="+", required=True, help="per run: Harbor job dirs, comma-joined")
    parser.add_argument("--json", type=Path, help="also write the summary here")
    parser.add_argument("--per-question", type=Path, help="also write per-question scores and flags here (CSV)")
    args = parser.parse_args(argv)
    subset = [int(x) for x in args.subset.read_text(encoding="utf-8").split()]
    original, harbor = [r.split(",") for r in args.original], [r.split(",") for r in args.harbor]
    summary = summarize(original, harbor, subset)

    print(f"Scored on {summary['scored_questions']} of {summary['subset_size']} questions"
          f" (left out after reruns: {summary['left_out'] or 'none'})")
    for side in ("original", "harbor"):
        runs = ", ".join(f"{x:.2f}" for x in summary[f"{side}_runs"])
        print(f"{side:>8}: {summary[side]}  runs [{runs}]  failed calls per run {summary[f'{side}_failed']}")
    print("Ranges overlap: " + ("yes" if summary["ranges_overlap"] else "NO"))
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if args.per_question:
        write_per_question(args.per_question, original, harbor, subset)


if __name__ == "__main__":
    main()
