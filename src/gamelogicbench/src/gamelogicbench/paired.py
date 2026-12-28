"""Offline checks for a fresh GameLogicBench cohort. Never starts a model."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import mean, stdev
import tomllib

from .sources import HARNESS_REVISION, TASKS_REVISION

TASKS = tuple(Path(__file__).with_name("parity_task_ids.txt").read_text().split())
PILOT = tuple(t for kind in ("atom", "combo", "repo")
              for t in [x for x in TASKS if x.startswith(kind + "_")][:2])
STAGES = {"pilot": PILOT, **{f"round-{i}": TASKS for i in range(1, 4)}}
SIDES = ("original", "harbor")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x") as out:
        json.dump(data, out, indent=2, sort_keys=True, allow_nan=False)
        out.write("\n")


def inventory(dataset):
    require(len(set(TASKS)) == len(TASKS) == 24, "Invalid parity list")
    require({p.name for p in dataset.iterdir() if p.is_dir()} == set(TASKS), "Wrong task set")
    result = {}
    for task in TASKS:
        root = dataset / task
        config = tomllib.loads((root / "task.toml").read_text())
        meta = config["metadata"]
        require(meta["upstream_task_id"] == task and
                meta["upstream_harness_revision"] == HARNESS_REVISION and
                meta["upstream_tasks_revision"] == TASKS_REVISION, f"Source drift: {task}")
        cells = read(root / "tests/private/evaluation.json")["cells"]
        keys = [(c["scenario"], c["seed"]) for c in cells]
        require(keys and len(keys) == len(set(keys)), f"Invalid manifest: {task}")
        tree = sha256()
        for f in sorted(root.rglob("*")):
            require(not f.is_symlink(), f"Unexpected symlink: {f}")
            if f.is_file() and f.name != ".DS_Store":
                tree.update(f"{f.relative_to(root)}\0{f.stat().st_mode & 0o111}\0{digest(f)}\n".encode())
        result[task] = {"tree": tree.hexdigest(), "cells": len(keys),
                        "prompt": digest(root / "instruction.md")}
    require(sum(t["cells"] for t in result.values()) == 507, "Unexpected cohort size")
    return result


def check_cells(rows, expected, task):
    require(Counter((c["scenario"], c["seed"]) for c in rows) ==
            Counter((c["scenario"], c["seed"]) for c in expected), f"Cell mismatch: {task}")
    for c in rows:
        require(c["task"] == task and type(c["passed"]) is bool and
                c.get("usable", True) is True and c["outcome"] not in
                {"killed_timeout", "killed_oom", "infra_error"}, f"Invalid verdict: {task}")
    return int(all(c["passed"] for c in rows))


def metrics(rounds):
    result = []
    for kind in ("", "atom", "combo", "repo"):
        ids = [t for t in TASKS if t.startswith(kind)]
        row = {"benchmark_name": "GameLogicBench" + ("/" + kind if kind else ""),
               "metric": "task_pass_rate_percent"}
        for side in SIDES:
            scores = [100 * sum(r[side][t]["reward"] for t in ids) / len(ids) for r in rounds]
            row[side + "_runs"] = scores
            row[side] = f"{mean(scores):.4f} ± {stdev(scores) / len(scores)**0.5:.4f}"
        result.append(row)
    return result


def overlap(row):
    a, b = row["original_runs"], row["harbor_runs"]
    return max(a) >= min(b) and max(b) >= min(a)


def single(paths):
    files = list(paths)
    require(len(files) == 1, f"Expected one attempt, found {len(files)}")
    return files[0]


def check_time(stage, task, side, path, finished):
    started = datetime.fromisoformat(read(stage / "start.json")["started"])
    now = datetime.now(timezone.utc)
    if started <= finished <= now:
        return None
    # The original process runs in a VM. Never silently widen the time window.
    # A receipt binds the host observations to immutable files for offline replay.
    receipt = stage / f"{task}.host-clock.json"
    require(side == "original" and receipt.is_file(), f"Clock discrepancy: {task}")
    proof = read(receipt)
    files = [stage / f"{task}.original.log", path.parent / "prompt.txt",
             path.parent / "trajectory.jsonl", path]
    times = []
    for file in files:
        record = proof[file.name]
        require(record["sha256"] == digest(file), f"Clock evidence changed: {task}")
        times.append(datetime.fromisoformat(record["host_created"]))
    require(started <= times[0] <= times[1] <= times[2] <= times[3] <= now,
            f"Invalid host creation order: {task}")
    require(abs((times[3] - finished).total_seconds() - proof["offset_seconds"]) < 2
            and abs(proof["offset_seconds"]) <= 120, f"Unverified VM clock: {task}")
    return digest(receipt)


def collect(stage, task, side, expected, lock):
    base = stage / side
    if side == "original":
        path = single(base.glob(f"*/{task}/sample_0/solve/status.json"))
        data = read(path)
        rev = data["tasks_commit"]
        require(data["usable"] is True and data["task"] == task and
                data["scaffold"] == "codex" and data["model"] == lock["model"] and
                data["effort"] == "high" and len(rev) >= 7 and TASKS_REVISION.startswith(rev),
                f"Invalid native solve: {task}")
        files = sorted(path.parents[1].glob("test/*/result.json"))
        rows = [read(f) for f in files]
        require(digest(path.parent / "prompt.txt") == lock["tasks"][task]["prompt"],
                f"Prompt drift: {task}")
        usage = data["session"]
    else:
        path = single(base.glob(f"**/{task}__*/result.json"))
        data = read(path)
        agent = data["agent_info"]
        require(not data.get("exception_info") and data.get("reward_valid", True) and
                data["task_name"] == "nju-link/" + task.replace("_", "-") and
                agent["name"] == "codex" and agent["version"] == lock["codex"] and
                agent["model_info"]["name"] == lock["model"] and
                data["config"]["agent"]["kwargs"]["reasoning_effort"] == "high",
                f"Invalid Harbor trial: {task}")
        files = [path.parent / "verifier/cells.jsonl"]
        rows = [json.loads(line) for line in files[0].read_text().splitlines()]
        usage = data["agent_result"] or {}
    reward = check_cells(rows, expected, task)
    if side == "harbor":
        require(data["verifier_result"]["rewards"]["reward"] == reward, "Inconsistent reward")
    finished = datetime.fromisoformat(data["finished_at"])
    receipt = check_time(stage, task, side, path, finished)
    tokens = usage.get("usage") or usage
    return {**({"clock_receipt_sha256": receipt} if receipt else {}),
            "reward": reward, "result_sha256": digest(path),
            "input_tokens": tokens.get("input_tokens", tokens.get("n_input_tokens")),
            "output_tokens": tokens.get("output_tokens", tokens.get("n_output_tokens")),
            "cached_tokens": tokens.get("cached_input_tokens", tokens.get("n_cache_tokens")),
            "verdicts_sha256": sha256("".join(map(digest, files)).encode()).hexdigest(),
            "finished_at": data["finished_at"], "reported_cost_usd": usage.get("cost_usd")}


def validate_config(config):
    require(set(config) == {"model", "codex", "harbor_commit", "adapter_commit",
                            "image_digest", "endpoint_host", "driver_sha256"},
            "Expected the documented lock fields only")
    require(config["model"] == "gpt-5-mini", "Use the original gateway alias")
    require(config["codex"] == "0.144.1", "Pin Codex")
    require(re.fullmatch(r"[a-zA-Z0-9.-]+", config["endpoint_host"]), "Use hostname only")
    for field in ("harbor_commit", "adapter_commit"):
        require(re.fullmatch("[0-9a-f]{40}", config[field]), f"Pin {field}")
    require(re.fullmatch("sha256:[0-9a-f]{64}", config["image_digest"]), "Pin image")
    require(re.fullmatch("[0-9a-f]{64}", config["driver_sha256"]), "Pin driver bundle")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inventory", "begin", "check", "report"])
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--checked-pilot", type=Path,
                        help="A completed, excluded calibration stage from before driver alignment")
    args = parser.parse_args()
    tasks = inventory(args.dataset)
    if args.action == "inventory":
        print(json.dumps(tasks, indent=2))
        return
    run = args.run
    require(run and (args.stage or args.action == "report"), "Supply --run and --stage")
    config = read(run / "config.json")
    validate_config(config)
    for task in tasks:
        agent = tomllib.loads((args.dataset / task / "task.toml").read_text())["agent"]
        require(agent["timeout_sec"] == 3600 and agent["network_mode"] == "allowlist" and
                agent["allowed_hosts"] == [config["endpoint_host"]], f"Agent drift: {task}")
    lock = dict(config, model_snapshot_verified=False, tasks=tasks, harness=HARNESS_REVISION, task_source=TASKS_REVISION,
                effort="high", budget_seconds=3600, checker=digest(Path(__file__)))
    seen = set()
    rounds = []
    previous = None
    for name, ids in STAGES.items():
        calibration = name == "pilot" and args.checked_pilot is not None
        stage = args.checked_pilot if calibration else run / name
        if calibration:
            require(args.stage != "pilot" and (stage / "checked.json").is_file(),
                    "An external pilot must already be checked")
            require(not (run / "pilot").exists(), "Conflicting pilots")
            lock["pilot_sha256"] = digest(stage / "checked.json")
        if args.action == "begin" and args.stage == name:
            stage.mkdir(mode=0o700)
            save(stage / "start.json", {"lock": lock, "ids": ids,
                                       "started": datetime.now(timezone.utc).isoformat()})
            return
        start = read(stage / "start.json")
        expected_lock = lock.copy()
        if calibration:
            # The pilot never contributes to a reported score. Only launcher and
            # checker revisions may change before freezing the first full round.
            expected_lock.pop("pilot_sha256")
            for key in ("driver_sha256", "checker"):
                expected_lock[key] = start["lock"][key]
        # An offline validator revision can be recorded separately. No override
        # is allowed for the driver, model, prompts, image or any run setting.
        revision = stage / "validator-revision.json"
        if revision.exists():
            note = read(revision)
            require(note["start_sha256"] == digest(stage / "start.json") and
                    note["new_checker"] == digest(Path(__file__)) and note["reason"],
                    "Invalid validator revision")
            expected_lock["checker"] = note["original_checker"]
        require(start["lock"] == expected_lock and start["ids"] == list(ids), f"Lock drift: {name}")
        require(previous is None or start["started"] >= previous, "Overlapping stages")
        pair = {s: {} for s in SIDES}
        for task in ids:
            expected = read(args.dataset / task / "tests/private/evaluation.json")["cells"]
            for side in SIDES:
                record = collect(stage, task, side, expected, lock)
                require(record["result_sha256"] not in seen, "Reused result")
                seen.add(record["result_sha256"])
                pair[side][task] = record
        report = stage / "checked.json"
        if args.action == "check" and args.stage == name and not report.exists():
            save(report, {"checked": datetime.now(timezone.utc).isoformat(), "pair": pair})
        checked = read(report)
        require(checked["pair"] == pair, f"Results changed: {name}")
        require(start["started"] <= checked["checked"], "Invalid check time")
        previous = checked["checked"]
        if args.action == "check" and args.stage == name:
            print(f"{name}: {len(ids)} tasks checked on each side")
            return
        if name != "pilot":
            rounds.append(pair)
    rows = metrics(rounds)
    print(json.dumps({"model_snapshot_verified": False, "metrics": rows, "range_overlap": {
        r["benchmark_name"]: overlap(r) for r in rows}}, indent=2))


if __name__ == "__main__":
    main()
