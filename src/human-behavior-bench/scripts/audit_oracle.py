"""Verify complete Harbor results against the selected scoring rule."""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean

from human_behavior_bench.adapter import PACKAGE, task_id


def audit(job, normalize_reference=False):
    job_result = json.loads((job / "result.json").read_text())
    cases = json.loads((PACKAGE / "cases.json").read_text())
    if not job_result["finished_at"] or job_result["stats"]["n_errored_trials"]:
        raise ValueError("Oracle job unfinished or errored")
    mode = "unit_sum_single_choice" if normalize_reference else "published"
    results = {}
    for file in job.glob("*/verifier/case_result.json"):
        row = json.loads(file.read_text())
        key = row["case_id"]
        if row.get("reference_mode", "published") != mode:
            raise ValueError(f"Unexpected verifier mode for {file}")
        if key in results or row["n_invalid"]:
            raise ValueError(f"Invalid or duplicate oracle result {key}")
        results[key] = float(file.with_name("reward.txt").read_text())
        assert results[key] == row["reward"]
    assert set(results) == {c["case_id"] for c in cases}
    affected = []
    for case in cases:
        assert case["type"] == "SCN"
        mass = sum(case["ground_truth"])
        published_bound = round(1 - abs(mass - 1)/2, 6)
        upper_bound = 1.0 if normalize_reference else published_bound
        reward = results[case["case_id"]]
        assert reward == upper_bound, case["case_id"]
        if published_bound < 1:
            affected.append({"task": task_id(case), "published_mass": round(mass, 6),
                             "published_max_reward": published_bound,
                             "max_reward": upper_bound, "harbor_reward": reward})
    return {"reference_mode": mode, "cases": len(results), "exceptions": 0, "at_theoretical_max": len(results),
            "mean_reward": mean(results.values()), "distribution": dict(Counter(results.values())),
            "affected": affected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job", type=Path)
    parser.add_argument("--normalize-reference", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(args.job, args.normalize_reference), indent=2))
