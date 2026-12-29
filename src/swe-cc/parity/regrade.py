"""Replay saved Original patches with SWE-bench's independent 4.1.0 harness.

Run on an isolated Docker engine. This never invokes an agent or edits a source
run. A missing report is an error, never a failed prediction.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import uuid
from importlib.metadata import version
from pathlib import Path

VERSION = "4.1.0"
MODEL = "deepseek/deepseek-flash"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources(root, dataset, *, submitted=False):
    rows = [
        json.loads(line) for line in dataset.read_text().splitlines() if line.strip()
    ]
    ids = {row["instance_id"] for row in rows}
    if len(ids) != len(rows) or not ids:
        raise ValueError("Expected a nonempty dataset with distinct instance IDs")
    for iid in ids:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+__[a-zA-Z0-9_.-]+", iid):
            raise ValueError(f"Invalid instance id {iid!r}")
    result = {}
    for patch in sorted(root.glob("round*/original/*/patch.diff")):
        rnd, iid = patch.parents[2].name, patch.parent.name
        if not re.fullmatch(r"round[123]", rnd) or iid not in ids:
            raise ValueError(f"Unexpected input {patch}")
        summary = patch.with_name("swe_cc_summary.json")
        if submitted:
            receipt = patch.with_name("submission.json")
            if not receipt.exists():
                continue
            s = json.loads(receipt.read_text())
            if s != {
                "instance_id": iid,
                "patch_sha256": digest(patch),
                "trajectory_sha256": digest(patch.with_name("trajectory.json")),
            }:
                raise ValueError(f"Stale submission receipt {receipt}")
        elif not summary.exists():
            continue  # An active producer has not committed its result yet.
        else:
            s = json.loads(summary.read_text())
            if s["instance_id"] != iid or not s.get("eval_report_valid"):
                raise ValueError(f"Invalid source summary {summary}")
        if not patch.read_bytes().strip():
            raise ValueError(f"Empty patch needs separate upstream handling: {patch}")
        result[rnd, iid] = patch
    if not result:
        raise ValueError(
            "No submitted Original patches found"
            if submitted
            else "No graded Original patches found"
        )
    return ids, result


def read_report(path, iid):
    record = json.loads(path.read_text())[iid]
    if type(record.get("resolved")) is not bool:
        raise ValueError(f"No boolean resolution in {path}")
    if not record.get("patch_exists") or not record.get("patch_successfully_applied"):
        raise ValueError(f"Check patch application in {path}")
    return record


def replay(patch, dataset, out, rnd, iid, dataset_hash, image_id):
    key = {
        "version": VERSION,
        "round": rnd,
        "instance_id": iid,
        "image_id": image_id,
        "patch_sha256": digest(patch),
        "dataset_sha256": dataset_hash,
    }
    root = out / rnd / iid
    root.mkdir(parents=True, exist_ok=True)
    result = root / "result.json"
    if result.exists():
        old = json.loads(result.read_text())
        if key != old["source"] or digest(root / old["report"]) != old["report_sha256"]:
            raise ValueError(
                f"Provenance mismatch at {root}. Use a fresh output directory."
            )
        return old
    run = "orig-" + uuid.uuid4().hex[:16]
    dest = root / run
    dest.mkdir()
    pred = dest / "predictions.json"
    pred.write_text(
        json.dumps(
            [
                {
                    "instance_id": iid,
                    "model_name_or_path": MODEL,
                    "model_patch": patch.read_text(),
                }
            ]
        )
    )
    cmd = [
        sys.executable,
        "-m",
        "swebench.harness.run_evaluation",
        "--dataset_name",
        str(dataset),
        "--split",
        "test",
        "--predictions_path",
        str(pred),
        "--instance_ids",
        iid,
        "--namespace",
        "swebench",
        "--cache_level",
        "instance",
        "--max_workers",
        "1",
        "--run_id",
        run,
    ]
    (dest / "invocation.json").write_text(
        json.dumps({"source": key, "argv": cmd}, indent=2)
    )
    with (dest / "harness.log").open("w") as log:
        subprocess.run(cmd, cwd=dest, stdout=log, stderr=subprocess.STDOUT, check=True)
    report = (
        dest
        / "logs/run_evaluation"
        / run
        / MODEL.replace("/", "__")
        / iid
        / "report.json"
    )
    if not report.is_file():
        raise RuntimeError(f"No official report. See {dest}/harness.log")
    rec = read_report(report, iid)
    if digest(patch) != key["patch_sha256"] or digest(dataset) != dataset_hash:
        raise RuntimeError("Input changed during replay")
    prev = json.loads(patch.with_name("swe_cc_summary.json").read_text())
    data = {
        "source": key,
        "report": str(report.relative_to(root)),
        "report_sha256": digest(report),
        "resolved": rec["resolved"],
        "previous_resolved": prev["resolved"],
    }
    tmp = dest / "result.tmp"
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(result)
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--runs",
        type=Path,
        required=True,
        help="Contains roundN/original/<id>/patch.diff",
    )
    ap.add_argument(
        "--dataset",
        type=Path,
        required=True,
        help="Raw SWE-bench Verified subset JSONL",
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--instances", nargs="+")
    ap.add_argument("--inventory", action="store_true")
    ap.add_argument(
        "--submitted",
        action="store_true",
        help="Read fresh Original submission receipts instead of historical graded summaries.",
    )
    args = ap.parse_args()
    dataset, runs, out = (p.resolve() for p in [args.dataset, args.runs, args.out])
    if out.is_relative_to(runs):
        ap.error("Use an output directory outside source runs")
    ids, patches = sources(runs, dataset, submitted=args.submitted)
    chosen = sorted(set(args.instances or ids))
    if not set(chosen) <= ids:
        ap.error("Unknown instance")
    missing = [
        (r, i)
        for i in chosen
        for r in ("round1", "round2", "round3")
        if (r, i) not in patches
    ]
    print(
        json.dumps({"available": len(chosen) * 3 - len(missing), "missing": missing}),
        flush=True,
    )
    if args.inventory:
        return
    if version("swebench") != VERSION:
        ap.error(f"Replay requires swebench=={VERSION}")
    import docker

    client = docker.from_env()
    data_hash = digest(dataset)
    failed = []
    for iid in chosen:
        name = (
            "swebench/sweb.eval.x86_64."
            + iid.lower().replace("__", "_1776_")
            + ":latest"
        )
        image = client.images.get(
            name
        )  # Require explicit platform-aware pull by the operator.
        if image.attrs["Architecture"] != "amd64":
            raise RuntimeError(f"Expected linux/amd64 for {name}")
        for (rnd, ident), path in patches.items():
            if ident != iid:
                continue
            try:
                record = replay(path, dataset, out, rnd, iid, data_hash, image.id)
                print(
                    rnd,
                    iid,
                    "original",
                    record["resolved"],
                    "previous",
                    record["previous_resolved"],
                    flush=True,
                )
            except (
                RuntimeError,
                OSError,
                subprocess.CalledProcessError,
                ValueError,
                KeyError,
            ) as exc:
                failed.append((rnd, iid))
                print("INCOMPLETE", rnd, iid, exc, file=sys.stderr, flush=True)
    if failed or missing:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
