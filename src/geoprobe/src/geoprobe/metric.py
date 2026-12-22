# /// script
# dependencies = []
# ///
"""Aggregate GeoProbe native errors by protocol and valid-field denominator."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path


def aggregate(rows: list[dict | None]) -> dict[str, float]:
    totals = defaultdict(float)
    missing = 0
    for row in rows:
        if row is None:
            missing += 1
            continue
        if not isinstance(row, dict) or not row:
            raise ValueError("Expected nonempty GeoProbe reward objects or null")
        for key, value in row.items():
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Nonfinite/nonnumeric reward: {key}")
            totals[key] += value
    result = {"recorded_cases": sum(value for key, value in totals.items() if key.endswith("__cases")), "missing_trials": missing}
    for key, value in sorted(totals.items()):
        if key.endswith("__cases"):
            protocol = key.removesuffix("__cases")
            result[key] = value
            result[f"{protocol}__valid_fraction"] = totals[f"{protocol}__valid"] / value
        elif key.endswith("__sum"):
            name = key.removesuffix("__sum")
            count = totals.get(name + "__n", 0)
            if count <= 0:
                raise ValueError(f"Missing denominator for {name}")
            result[name] = value / count
            result[name + "__n"] = count
    return result


def audit_job(job_dir: Path) -> dict:
    """Report only completed, nonexceptional scores from a Harbor job ledger."""
    job = json.loads((job_dir / "result.json").read_text())
    rows, attempts = [], []
    for file in sorted(job_dir.glob("*/result.json")):
        trial = json.loads(file.read_text())
        rewards = (trial.get("verifier_result") or {}).get("rewards")
        exception = trial.get("exception_info")
        if exception is not None:
            status = "exception_with_reward" if rewards is not None else "exception_without_reward"
        elif not trial.get("finished_at") or not rewards or trial.get("reward_valid") is False:
            status = "missing_or_invalid_reward"
        else:
            status = "scored"
        rows.append(rewards if status == "scored" else None)
        attempts.append({"trial": file.parent.name, "task_name": trial.get("task_name"),
                         "status": status, "exception_type": (exception or {}).get("exception_type")})
    expected = job.get("n_total_trials")
    complete = bool(job.get("finished_at")) and expected == len(attempts) and all(row is not None for row in rows)
    return {"complete": complete, "expected_trials": expected, "observed_trials": len(attempts),
            "aggregated_native_metrics": aggregate(rows), "attempts": attempts}


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("-i", "--input-path", type=Path, help="Harbor uv-script metric input, reward rows only")
    source.add_argument("--job-dir", type=Path, help="Audit complete trial records, including exceptions")
    parser.add_argument("-o", "--output-path", type=Path, required=True)
    args = parser.parse_args()
    if args.job_dir:
        result = audit_job(args.job_dir)
    else:
        rows = [json.loads(line) for line in args.input_path.read_text().splitlines() if line.strip()]
        result = aggregate(rows)
    args.output_path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return 1 if args.job_dir and not result["complete"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
