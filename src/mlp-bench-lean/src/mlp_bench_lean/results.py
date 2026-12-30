"""Reconcile all original or Harbor verdicts, giving equal weight to targets."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from .adapter import REV, target_order
from .provenance import check_harbor, check_native, decode, read

MANIFEST_HASH = "70853628f0ddbd24e5dad4d36380d276c4f2b41b7691b58846d305cd5e8e3e0f"
SMOKE = (0, 1, *range(20, 26))


def check_counts(count, solved, flags):
    if (
        type(count) is not int
        or type(solved) is not int
        or count not in (1, 3)
        or not isinstance(flags, list)
        or any(type(f) is not bool for f in flags)
        or len(flags) != count
        or sum(flags) != solved
    ):
        raise ValueError("Invalid target count, flags or solved total")


def original(folder, confirmed_empty=()):
    with (folder / "scores.jsonl").open() as stream:
        for line in stream:
            result = decode(line)
            key = result["id"]
            targets = result["targets"]
            flags = [t["per_target_solved"] for t in targets]
            check_counts(result["n_targets"], result["n_targets_solved"], flags)
            if result["kernel_unsound"] is not False or any(
                t.get("kernel_unsound") for t in targets
            ):
                raise ValueError("Review native axiom checks: " + key)
            if key in confirmed_empty and result.get("error") == "no completed file":
                if result["checked"] is not False or any(flags):
                    raise ValueError("Contradictory no-answer record")
                ids = [key + "::" + t["label"] for t in targets]
            elif result.get("error") or result["checked"] is not True:
                raise ValueError("Unresolved native grading issue for " + key)
            else:
                ids = [t["target_id"] for t in targets]
            yield key, flags, None, target_order(ids)


def harbor(folder, statuses=None, protocol=None):
    statuses = statuses or {}
    job_id = read(folder / "result.json")["id"] if protocol is not None else None
    identity = None
    for trial in sorted(folder.iterdir()):
        if not trial.is_dir():
            continue
        if not (trial / "result.json").is_file():
            if (trial / "verifier").exists() or (trial / "config.json").exists():
                raise ValueError("Unfinished trial: " + trial.name)
            continue
        result = read(trial / "result.json")
        verifier = trial / "verifier"
        report = read(verifier / "targets.json")
        key = report["id"]
        reviewed = statuses.get(key)
        error = result.get("exception_info")
        if (
            result.get("reward_valid") is not True
            or result.get("step_results")
            or result.get("verifier_environment_mode") != "separate"
            or (
                error is not None
                and not (
                    error.get("exception_type") == "AgentTimeoutError"
                    and reviewed == "budget"
                )
            )
        ):
            raise ValueError("Review trial failure or verifier mode: " + trial.name)
        if protocol is not None:
            check_harbor(result, report, protocol)
            if (
                result["config"]["job_id"] != job_id
                or result["trial_name"] != trial.name
            ):
                raise ValueError("Harbor job or trial mismatch")
        current = (result.get("agent_info"), result.get("config", {}).get("job_id"))
        if identity is not None and identity != current:
            raise ValueError("Mixed Harbor runs")
        identity = current
        flags = report["flags"]
        check_counts(report["targets"], report["solved"], flags)
        status = report["status"]
        if status == "empty" and (any(flags) or reviewed != "no_answer"):
            raise ValueError("Unconfirmed or inconsistent empty trial")
        if status not in {"empty", "compiled", "diagnostic"}:
            raise ValueError("Unknown grading status: " + trial.name)
        if type(report["whole_file_ok"]) is not bool or (
            status == "empty" and report["whole_file_ok"]
        ):
            raise ValueError("Missing or inconsistent whole-file diagnostic")
        metrics = result["verifier_result"]["rewards"]
        for receipt in (metrics, read(verifier / "reward.json")):
            if (
                type(receipt["research"]) not in (int, float)
                or receipt["research"] != int(len(flags) == 3)
                or type(receipt["reward"]) not in (int, float)
                or not math.isclose(
                    receipt["reward"], sum(flags) / len(flags), rel_tol=0, abs_tol=1e-12
                )
            ):
                raise ValueError("Reward or weight mismatch: " + trial.name)
        if (
            receipt != metrics
            or float((verifier / "reward.txt").read_text()) != metrics["reward"]
        ):
            raise ValueError("Reward and trial summary disagree in " + trial.name)
        yield key, flags, result["task_name"], report["target_order"]


def reconcile(manifest, records, smoke=False):
    indices = SMOKE if smoke else range(80)
    if len(manifest) != 80 or len({m["id"] for m in manifest}) != 80:
        raise ValueError("Use the frozen full manifest, including for smoke tests")
    for i, m in enumerate(manifest):
        if m["targets"] != (3 if i < 20 else 1) or m["revision"] != REV:
            raise ValueError("Unexpected target weights or revision")
    expected = {manifest[i]["id"]: i for i in indices}
    panel = {}
    for key, flags, name, order in records:
        if key not in expected:
            raise ValueError("Unexpected or duplicate session: " + key)
        i = expected.pop(key)
        if order != manifest[i]["target_order"]:
            raise ValueError("Target order mismatch: " + key)
        task = manifest[i]["task"]
        if name is not None and name not in {task, "mlp-bench-lean/" + task}:
            raise ValueError("Mismatched task: " + key)
        if len(flags) != manifest[i]["targets"] or any(
            type(v) is not bool for v in flags
        ):
            raise ValueError("Incomplete or nonboolean target verdicts: " + key)
        panel[i] = "".join(str(int(f)) for f in flags)
    if expected:
        raise ValueError(f"Missing {len(expected)} sessions")
    return dict(sorted(panel.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("side", choices=["original", "harbor"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--export", type=Path, help="CSV output for a manually reviewed run"
    )
    parser.add_argument("--protocol", type=Path)
    parser.add_argument("--run-id", help="Optional expected run identity for export")
    parser.add_argument("--trial", type=int, choices=[1, 2, 3])
    parser.add_argument(
        "--statuses",
        type=Path,
        help="Reviewed JSON map of row numbers to ok, budget or no_answer",
    )
    a = parser.parse_args()
    manifest = read(a.manifest)
    if (
        hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        != MANIFEST_HASH
    ):
        parser.error("Expected the frozen 80-row manifest in release order")
    selection = SMOKE if a.smoke else range(80)
    statuses = read(a.statuses) if a.statuses else {}
    if a.statuses and (
        set(statuses) != set(map(str, selection))
        or any(s not in {"ok", "budget", "no_answer"} for s in statuses.values())
    ):
        parser.error("Every assigned row needs one reviewed status")
    labels = {manifest[i]["id"]: statuses[str(i)] for i in selection if a.statuses}
    protocol = None
    if a.export:
        if not all([a.protocol, a.statuses, a.trial]):
            parser.error("CSV export needs --protocol, --statuses and --trial")
        if a.smoke and a.trial != 1:
            parser.error("Smoke panel has one trial")
        raw = a.protocol.read_bytes()
        protocol = decode(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if protocol["manifest_sha256"] != MANIFEST_HASH:
            parser.error("Protocol manifest differs from this release")
        if a.side == "original":
            run_id = check_native(a.folder, labels, protocol["original_model"])
        else:
            from uuid import UUID

            run_id = str(UUID(read(a.folder / "result.json")["id"]))
        if a.run_id is not None and a.run_id != run_id:
            parser.error("Supplied ID does not match the source run")
    empty = {key for key, status in labels.items() if status == "no_answer"}
    records = (
        original(a.folder, empty)
        if a.side == "original"
        else harbor(a.folder, labels, protocol)
    )
    panel = reconcile(manifest, records, a.smoke)
    if any(
        "1" in bits and statuses.get(str(i)) == "no_answer" for i, bits in panel.items()
    ):
        parser.error("No-answer record has a solved target")
    if a.export:
        with a.export.open("x", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(
                ["protocol_sha256", "run_id", "side", "trial", "row", "status", "bits"]
            )
            writer.writerows(
                [digest, run_id, a.side, a.trial, i, statuses[str(i)], bits]
                for i, bits in panel.items()
            )
    solved = sum(v.count("1") for v in panel.values())
    total = sum(map(len, panel.values()))
    print(
        json.dumps(
            {
                "sessions": len(panel),
                "solved": solved,
                "targets": total,
                "rate": solved / total,
            }
        )
    )


if __name__ == "__main__":
    main()
