"""Read-only audit for one local Harbor 0.30.0 SOL-ExecBench oracle run.

The output deliberately omits task identifiers, trial paths, source and trace bodies.
"""

import argparse
import hashlib
import json
import sys
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

from sol_execbench.adapter import SOL_EXECBENCH_GIT_COMMIT, DATASET_REVISION

# The directory exclusion also applies if a submission is a directory by mistake.
# Use a different host path for the filtered copy of Harbor's default bind mount.
ARTIFACTS = [
    {"source": "/workspace/solution.py", "exclude": ["*"]},
    {"source": "/logs/artifacts", "destination": "empty-publish", "exclude": ["*"]},
]

DATA_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError)


# Bind the published selections to task names, definitions and workload multiplicities.
# The input dataset digest is checked separately before task generation.
SCOPES = {
    216: (3669, "dae091a21b0ada90a80b34239da66e51411c6454ca078917bc937329872ccd11"),
    235: (3957, "3c913087cfbb0e1176fef1c1a3ed1388b733ce209b1052e708b57d1641469479"),
    194: (3283, "18e3cd048d0b2859869d916189eeba8844c3b39d3bd63c84fdc817c13b15a1eb"),
}


def matches_scope(tasks, count):
    if len(tasks) != count:
        return False
    if count not in SCOPES:
        return True
    workloads, digest = SCOPES[count]
    rows = sorted((name, d, sorted(ids.items())) for name, (d, ids, _) in tasks.items())
    encoded = json.dumps(rows, separators=(",", ":")).encode()
    return (
        sum(sum(ids.values()) for _, ids, _ in tasks.values()) == workloads
        and hashlib.sha256(encoded).hexdigest() == digest
    )


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def inventory(dataset):
    tasks = {}
    for file in dataset.glob("*/task.toml"):
        cfg = tomllib.loads(file.read_text())
        name = cfg["task"]["name"]
        tests = file.parent / "tests"
        meta = read_json(tests / "task_meta.json")
        workloads = Counter(w["uuid"] for w in lines(tests / "problem/workload.jsonl"))
        if (
            name in tasks
            or not workloads
            or meta["upstream_commit"] != SOL_EXECBENCH_GIT_COMMIT
            or meta["dataset_revision"] != DATASET_REVISION
        ):
            raise ValueError(
                "Duplicate task, empty workloads or mismatched upstream revision"
            )
        if (
            cfg["verifier"]["environment_mode"] != "separate"
            or cfg["environment"]["gpus"] != 1
            or cfg["environment"].get("network_mode") != "no-network"
            or cfg["agent"]["network_mode"] != "no-network"
            or cfg["verifier"]["network_mode"] != "no-network"
            or cfg.get("artifacts") != ARTIFACTS
        ):
            raise ValueError("Unexpected task isolation or GPU settings")
        tasks[name] = (meta["definition_name"], workloads, file.parent)
    if not tasks:
        raise ValueError("Dataset has no tasks")
    return tasks


def task_checksum(folder):
    from harbor.models.task.task import Task

    return Task(folder).checksum


def device_label(path):
    label = read_json(path)["gpu"]
    if not isinstance(label, str) or not label.strip():
        raise ValueError("Missing private GPU label")
    return label


def check_handoff(trial, folder):
    """Check Harbor 0.30.0's collected payload for a successful oracle trial."""
    root = trial / "artifacts"
    entries = read_json(root / "manifest.json")
    if not isinstance(entries, list) or len(entries) != len(ARTIFACTS):
        return False
    expected = {
        "/workspace/solution.py": ("artifacts/workspace/solution.py", "file", []),
        "/logs/artifacts": ("artifacts/empty-publish", "directory", ["*"]),
    }
    for entry in entries:
        if (
            entry.get("service") not in (None, "main")
            or entry.get("status") != "ok"
            or expected.pop(entry["source"], None)
            != (entry["destination"], entry["type"], entry["exclude"])
        ):
            return False
    candidate = root / "workspace/solution.py"
    empty = root / "empty-publish"
    return (
        candidate.is_file()
        and not candidate.is_symlink()
        and empty.is_dir()
        and not empty.is_symlink()
        and not any(empty.iterdir())
        and candidate.read_bytes() == (folder / "solution/reference.py").read_bytes()
    )


def classify(trial, result, definition, expected, folder, gpu, exact_label):
    if (
        result["agent_info"]["name"] != "oracle"
        or result.get("verifier_environment_mode") != "separate"
    ):
        return "wrong_agent_or_mode"
    if result.get("exception_info") is not None:
        exc = result["exception_info"].get("exception_type", "")
        return "timeout" if "timeout" in exc.lower() else "exception"
    if result["config"]["environment"]["type"] != "docker":
        return "wrong_environment"
    if result.get("task_checksum") != task_checksum(folder):
        return "different_task_revision"
    if not result.get("finished_at"):
        return "unfinished"
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    if type(reward) not in (float, int) or reward not in (0, 1):
        return "missing_or_invalid_reward"
    verifier = trial / "verifier"
    if reward == 0:
        return "reward_zero"
    if (verifier / "reward.txt").read_text().strip() != "1":
        return "reward_conflict"
    if not check_handoff(trial, folder):
        return "artifact_mismatch"
    observed = Counter()
    for trace in lines(verifier / "benchmark.jsonl"):
        evaluation = trace.get("evaluation") or {}
        if (
            trace.get("definition") != definition
            or trace.get("solution") != "harbor_" + definition
            or evaluation.get("status") != "PASSED"
        ):
            return "trace_conflict"
        hardware = (evaluation.get("environment") or {}).get("hardware", "")
        if exact_label is not None:
            if hardware != exact_label:
                return "gpu_unconfirmed"
        elif gpu.casefold() not in hardware.casefold().split():
            return "gpu_unconfirmed"
        observed[trace["workload"]["uuid"]] += 1
    return "passed" if observed == expected else "workload_mismatch"


def audit(dataset, job, count, gpu="B200", *, device_record=None):
    exact_label = device_label(device_record) if device_record is not None else None
    expected = inventory(dataset)
    if not job.is_dir():
        raise ValueError("Job directory missing")
    trials = defaultdict(list)
    unreadable = 0
    incomplete = sum(
        not (p.parent / "result.json").is_file() for p in job.glob("*/config.json")
    )
    for file in job.glob("*/result.json"):
        try:
            result = read_json(file)
            trials[result["task_name"]].append((file.parent, result))
        except DATA_ERRORS:
            unreadable += 1
    outcomes = Counter()
    for name, (definition, workloads, folder) in expected.items():
        attempts = trials.get(name, [])
        if not attempts:
            outcomes["missing_trial"] += 1
        elif len(attempts) > 1:
            outcomes["duplicate_trial"] += 1
        else:
            try:
                outcomes[
                    classify(
                        *attempts[0], definition, workloads, folder, gpu, exact_label
                    )
                ] += 1
            except DATA_ERRORS:
                outcomes["unreadable_evidence"] += 1
    extra = sum(
        len(attempts) for name, attempts in trials.items() if name not in expected
    )
    workload_count = sum(sum(w.values()) for _, w, _ in expected.values())
    scope_ok = matches_scope(expected, count)
    ok = (
        scope_ok
        and count == outcomes["passed"]
        and not extra
        and not unreadable
        and not incomplete
    )
    return {
        "all_passed": ok,
        "scope_matches": scope_ok,
        "planned_tasks": count,
        "gpu_check": "private runtime label"
        if exact_label is not None
        else "model token",
        "incomplete_trials": incomplete,
        "dataset_tasks": len(expected),
        "expected_workloads": workload_count,
        "outcomes": dict(sorted(outcomes.items())),
        "unexpected_trials": extra,
        "unreadable_results": unreadable,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("job", type=Path)
    parser.add_argument("--expected-tasks", type=int, default=216)
    device = parser.add_mutually_exclusive_group(required=True)
    device.add_argument("--gpu", help="Required model token in every trace")
    device.add_argument(
        "--device-record", type=Path, help="Private JSON with the exact GPU label"
    )
    args = parser.parse_args()
    try:
        report = audit(
            args.dataset,
            args.job,
            args.expected_tasks,
            args.gpu,
            device_record=args.device_record,
        )
    except ImportError as exc:
        parser.error(f"Run with Harbor 0.30.0 installed: {exc}")
    except DATA_ERRORS as exc:
        print(json.dumps({"all_passed": False, "input_error": type(exc).__name__}))
        sys.exit(2)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["all_passed"] else 1)
