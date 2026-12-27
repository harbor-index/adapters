"""Audit OpenCode attempt coverage and exact rewards using local reference files."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def audit(tasks: Path, receipts: Path):
    manifest = Path(__file__).resolve().parents[1] / "src/braillebench/manifest.json"
    expected = {"grade-2-" + key for key in json.loads(manifest.read_bytes())["images"]}
    by_task = defaultdict(list)
    with receipts.open(encoding="utf8", newline="") as f:
        for row in csv.DictReader(f):
            by_task[row["task"]].append(row)
    assert set(by_task) == expected and len(expected) == 44
    logs = set()
    states = Counter()
    hits = []
    first_pass = Counter()
    for task, rows in by_task.items():
        assert 1 <= len(rows) <= 3
        if len(rows) == 3:
            assert {row["status"] for row in rows[:2]} == {
                "startup_error",
                "agent_timeout",
            }
        started = [row for row in rows if int(row["steps"]) > 0]
        assert started, "A startup failure alone is not an attempted image"
        first_pass[started[0]["status"]] += 1
        target = (tasks / task / "tests/target.txt").read_bytes()
        accepted = {
            hashlib.sha256(target + eol).hexdigest() for eol in (b"", b"\n", b"\r\n")
        }
        for i, row in enumerate(rows, 1):
            assert int(row["attempt"]) == i and row["run"].isdigit()
            status = row["status"]
            states[status] += 1
            if row["log_sha"]:
                assert re.fullmatch("[a-f0-9]{64}", row["log_sha"])
                assert row["log_sha"] not in logs
                logs.add(row["log_sha"])
            if status != "scored":
                assert status in {
                    "agent_timeout",
                    "startup_error",
                    "quota_interruption",
                }
                assert not row["reward"] and not row["output_sha"]
                continue
            assert i == len(rows), "Already scored; a later attempt is invalid"
            assert row["log_sha"] and int(row["steps"]) > 0
            digest = row["output_sha"]
            assert not digest or re.fullmatch("[a-f0-9]{64}", digest)
            assert float(row["reward"]) == int(digest in accepted)
            if digest in accepted:
                hits.append(task)
    print("First executed attempt per image:", dict(first_pass))
    print("Distinct images:", len(by_task), "Attempts:", dict(states))
    print("Exact:", len(hits), "Scored:", states["scored"], "Images:", sorted(hits))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O so all validation checks are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path)
    parser.add_argument(
        "--receipts", type=Path, default=Path(__file__).with_name("opencode.csv")
    )
    args = parser.parse_args()
    audit(args.tasks, args.receipts)
