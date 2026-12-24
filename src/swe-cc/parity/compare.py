"""Compare saved Original reports with independent SWE-bench replay, without Docker."""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

from regrade import MODEL, VERSION, digest, read_report, sources


def load(path):
    return json.loads(path.read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def tests(record):
    """Test order is immaterial. Keep the bucket as part of each test identity."""
    outcomes = {}
    for bucket in ("FAIL_TO_PASS", "PASS_TO_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL"):
        for outcome in ("success", "failure"):
            for test in record["tests_status"][bucket][outcome]:
                key = (bucket, test)
                require(key not in outcomes, f"Duplicate test {key}")
                outcomes[key] = outcome
    return outcomes


def compare_one(out, rnd, iid, patch, dataset_hash):
    row = {
        "round": rnd,
        "instance_id": iid,
        "state": "no_input",
        "old": None,
        "official": None,
        "same_resolved": None,
        "same_tests": None,
        "changes": [],
        "patch_sha256": None,
        "old_report_sha256": None,
        "report_sha256": None,
        "report": None,
    }
    if patch is None:
        return row
    old_path = patch.with_name("eval_report.json")
    old = read_report(old_path, iid)
    summary = load(patch.with_name("swe_cc_summary.json"))
    require(summary["resolved"] is old["resolved"], f"Historical mismatch at {patch}")
    row.update(
        state="pending",
        old=old["resolved"],
        patch_sha256=digest(patch),
        old_report_sha256=digest(old_path),
    )
    result = out / rnd / iid / "result.json"
    if not result.is_file():
        return row
    rec = load(result)
    key = rec["source"]
    report = result.parent / rec["report"]
    require(
        report.resolve().is_relative_to(result.parent.resolve()), f"Outside {result}"
    )
    require(
        key
        == {
            "round": rnd,
            "instance_id": iid,
            "version": VERSION,
            "image_id": key["image_id"],
            "patch_sha256": row["patch_sha256"],
            "dataset_sha256": dataset_hash,
        }
        and key["image_id"]
        and digest(report) == rec["report_sha256"],
        f"Replay provenance mismatch at {result}",
    )
    prediction = result.parent / Path(rec["report"]).parts[0] / "predictions.json"
    require(
        load(prediction)
        == [
            {
                "instance_id": iid,
                "model_name_or_path": MODEL,
                "model_patch": patch.read_text(),
            }
        ],
        f"Wrong input at {prediction}",
    )
    new = read_report(report, iid)
    require(
        new["resolved"] is rec["resolved"]
        and old["resolved"] is rec["previous_resolved"],
        f"Score mismatch at {result}",
    )
    before, after = tests(old), tests(new)
    changes = [
        {"bucket": k[0], "test": k[1], "old": before.get(k), "official": after.get(k)}
        for k in sorted(before.keys() | after.keys())
        if before.get(k) != after.get(k)
    ]
    row.update(
        state="scored",
        official=new["resolved"],
        same_resolved=old["resolved"] == new["resolved"],
        same_tests=not changes,
        changes=changes,
        report_sha256=rec["report_sha256"],
        report=str(report.relative_to(out)),
    )
    return row


def compare(runs, dataset, out):
    ids, patches = sources(runs, dataset)
    dataset_hash = digest(dataset)
    rows, rounds = [], []
    for rnd in ("round1", "round2", "round3"):
        batch = [
            compare_one(out, rnd, i, patches.get((rnd, i)), dataset_hash)
            for i in sorted(ids)
        ]
        rows.extend(batch)
        done = [r for r in batch if r["state"] == "scored"]
        rounds.append(
            {
                "round": rnd,
                "expected": len(batch),
                "inputs": sum(r["old"] is not None for r in batch),
                "paired": len(done),
                "old_on_pairs": sum(r["old"] for r in done),
                "official_on_pairs": sum(r["official"] for r in done),
                "changed_resolved": sum(not r["same_resolved"] for r in done),
                "changed_tests": sum(not r["same_tests"] for r in done),
            }
        )
    complete = all(r["state"] == "scored" for r in rows)
    estimates = {}
    if complete:
        for name in ("old", "official"):
            values = [100 * r[name + "_on_pairs"] / r["expected"] for r in rounds]
            estimates[name] = {
                "mean_pct": statistics.mean(values),
                "sample_sem_pct": statistics.stdev(values) / len(values) ** 0.5,
            }
    return {
        "dataset_sha256": dataset_hash,
        "swebench": VERSION,
        "complete": complete,
        "rounds": rounds,
        "estimates": estimates,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--runs", "--dataset", "--out"):
        parser.add_argument(flag, type=Path, required=True)
    parser.add_argument("--csv", action="store_true")
    args = parser.parse_args()
    report = compare(args.runs, args.dataset, args.out)
    if args.csv:
        writer = csv.DictWriter(sys.stdout, fieldnames=list(report["rows"][0]))
        writer.writeheader()
        for row in report["rows"]:
            writer.writerow(
                {**row, "changes": json.dumps(row["changes"], ensure_ascii=False)}
            )
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["complete"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
