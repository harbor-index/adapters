"""Collect per-run accuracy for both sides of the parity experiment.

Original side: the accuracy OpenCompass writes to
``<run>/<timestamp>/results/<model>/maritimebench.json``.
Harbor side: mean reward over the trials in a Harbor job directory. Trials
that ended in an exception are listed separately and not scored as 0.

    python collect_results.py --original out/run1 out/run2 out/run3 \
        --harbor jobs/mb-parity-run1 jobs/mb-parity-run2 jobs/mb-parity-run3
"""

import argparse
import json
import statistics
from pathlib import Path


def original_accuracy(run_dir: Path) -> float:
    (path,) = run_dir.glob("*/results/*/maritimebench.json")
    return json.loads(path.read_text(encoding="utf-8"))["accuracy"]


def harbor_accuracy(job_dir: Path) -> tuple[float, int, list[str]]:
    rewards, errors = [], []
    for result in sorted(job_dir.glob("*/result.json")):
        data = json.loads(result.read_text(encoding="utf-8"))
        if data.get("exception_info"):
            errors.append(result.parent.name)
            continue
        rewards.append(data["verifier_result"]["rewards"]["reward"])
    return 100 * sum(rewards) / len(rewards), len(rewards), errors


def summarize(name: str, values: list[float]) -> None:
    mean = statistics.mean(values)
    sem = statistics.stdev(values) / len(values) ** 0.5 if len(values) > 1 else 0.0
    runs = ", ".join(f"{v:.2f}" for v in values)
    print(f"{name}: {mean:.2f} ± {sem:.2f}  runs [{runs}]")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", nargs="*", type=Path, default=[])
    parser.add_argument("--harbor", nargs="*", type=Path, default=[])
    args = parser.parse_args()

    original = [original_accuracy(d) for d in args.original]
    harbor = []
    for job in args.harbor:
        acc, scored, errors = harbor_accuracy(job)
        print(f"{job.name}: {scored} scored, {len(errors)} errors {errors}")
        harbor.append(acc)
    if original:
        summarize("original", original)
    if harbor:
        summarize("harbor", harbor)


if __name__ == "__main__":
    main()
