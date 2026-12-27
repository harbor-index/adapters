"""Prepare and inspect isolated Harbor controls; never alter the full task set.

Run check_grading.py first. The native outputs supply both the exact executed
programs and observed expectations; no successful status is invented here.
"""
import argparse
import json
from pathlib import Path
import shutil

CASES = ("known_good_edit", "unchanged", "wrong_chart_reference",
         "partial_credit", "missing_output", "invalid_output")


def prepare(args):
    source = args.tasks_dir / "wtm-bench-2320"
    if args.output_dir.exists():
        raise FileExistsError("Choose a clean control directory")
    comparisons = json.loads((args.native_dir / "grading-comparison.json").read_text())
    expectations = {r["case"]: r for r in comparisons}
    args.output_dir.mkdir(parents=True)
    manifest = []
    for case in CASES:
        native = json.loads((args.native_dir / "traces" / f"{case}.json").read_text())
        codes = native["codes"]
        assert native["tool_successes"] == expectations[case]["recorded_execution_successes"]
        if not codes:
            raise ValueError(f"No actual native operations for {case}")
        slug = "wtm-control-" + case.replace("_", "-")
        dest = args.output_dir / slug
        shutil.copytree(source, dest)
        config = (dest / "task.toml").read_text()
        (dest / "task.toml").write_text(config.replace("microsoft/wtm-bench-2320", "microsoft/" + slug))
        (dest / "solution/operations.json").write_text(json.dumps({"codes": codes}, indent=2))
        manifest.append({"task": "microsoft/" + slug, "case": case,
                         "expected": expectations[case]["workbook_metric"],
                         "native_score": expectations[case]["native"]["score"]})
    (args.output_dir / "control-manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Prepared {len(manifest)} controls from actually executed native traces")


def inspect(args):
    expected = {r["task"]: r for r in json.loads((args.tasks_dir / "control-manifest.json").read_text())}
    results = {}
    for path in args.jobs_dir.glob("*/result.json"):
        result = json.loads(path.read_text())
        name = result["task_name"]
        if name not in expected or name in results:
            raise ValueError(f"Unexpected or duplicate control {name}")
        reward = (result.get("verifier_result") or {}).get("rewards", {}).get("reward")
        details = json.loads((path.parent / "verifier/details.json").read_text())
        trace = json.loads((path.parent / "artifacts/output/tool-history.json").read_text())
        record = dict(expected[name], harbor_reward=reward,
                      exception=result.get("exception_info"),
                      missing_output=details["missing_output"],
                      tool_successes=[r["success"] for r in trace])
        record["equal"] = reward == record["expected"] and record["exception"] is None
        results[name] = record
    report = {"expected": len(expected), "completed": len(results),
              "all_equal": len(results) == len(expected) and all(r["equal"] for r in results.values()),
              "results": [results[k] for k in sorted(results)]}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if not report["all_equal"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    prep = subs.add_parser("prepare")
    prep.add_argument("--tasks-dir", type=Path, required=True)
    prep.add_argument("--native-dir", type=Path, required=True)
    prep.add_argument("--output-dir", type=Path, required=True)
    check = subs.add_parser("inspect")
    check.add_argument("--tasks-dir", type=Path, required=True)
    check.add_argument("--jobs-dir", type=Path, required=True)
    check.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (prepare if args.command == "prepare" else inspect)(args)


if __name__ == "__main__":
    main()
