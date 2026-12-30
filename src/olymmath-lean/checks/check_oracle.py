"""Cross-check isolated Harbor oracle receipts, one per frozen source ID."""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from olymmath_lean.adapter import load_records


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(archives, source):
    rows = load_records(source)
    receipts = {}
    for archive in archives:
        with zipfile.ZipFile(archive) as z:
            raw = {}
            for file in z.namelist():
                if not re.fullmatch(r"jobs/olympiad/[^/]+/result.json", file):
                    continue
                trial = json.loads(z.read(file))
                task = trial["task_name"].split("/")[-1]
                require(task in rows and task not in raw and task not in receipts, task)
                folder = file.removesuffix("result.json")
                require(trial["agent_info"]["name"] == "oracle", task)
                require(trial["verifier_environment_mode"] == "separate", task)
                require(not trial.get("exception_info"), task)
                require(trial["verifier_result"]["rewards"]["reward"] == 1, task)
                require(z.read(folder + "verifier/reward.txt").strip() == b"1", task)
                for log in z.namelist():
                    if log.startswith(folder + "verifier/") and log.endswith(".txt"):
                        require(b"PANIC" not in z.read(log), log)
                raw[task] = trial["task_checksum"]
            for record in json.loads(z.read("oracle.json")):
                task = record["task"]
                require(raw.pop(task) == record["checksum"], task)
                require(record["reward"] == 1 and not record["error"], task)
                for key in ("identical", "isolated", "oracle", "receipt"):
                    require(record[key] is True, task + ": " + key)
                expected = rows[task]["formal_proof"].encode()
                require(record["proof"] == hashlib.sha256(expected).hexdigest(), task)
                receipts[task] = record
            require(not raw, f"Missing receipts in {archive}: {raw}")
    require(
        rows.keys() == receipts.keys(), f"Missing IDs: {rows.keys() - receipts.keys()}"
    )
    return [receipts[t] for t in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = check(args.archives, args.source)
    if args.output:
        args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(
        f"OlymMATH-LEAN | Harbor 0.29.0 | Oracle: {len(results)}/{len(results)} | Mean reward: 1.0000"
    )
    print(
        "Unique IDs, original proof hashes, separate verifiers and raw reward receipts verified."
    )
