"""Reconcile planned parity attempts with controller records and verifier rewards.

The plan is an explicit JSON list of {run, side, query_id, record, details}.
Paths are relative to the plan. Keep it and run.json on the trusted controller;
agent-provided artifacts and Harbor's aggregate mean are not accounting inputs.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from .adapter import RELEASE_IDS, TASKS

PROTOCOL_FIELDS = ("upstream_revision", "algorithm_sha256", "method", "chain_depth_limit",
                   "model", "decoding", "budgets_sec")


def summarize(plan, root):
    root = Path(root)
    groups = defaultdict(list)
    keys = set()
    for item in plan:
        key = (item["side"], str(item["run"]), int(item["query_id"]))
        if key in keys or key[0] not in ("original", "harbor") or key[2] not in TASKS:
            raise ValueError("Invalid or duplicate planned attempt")
        keys.add(key)
        groups[key[:2]].append(item)
    if not groups:
        raise ValueError("Empty attempt plan")
    historical_ids = {608, 1073, 23982, 66018, 79620}
    scope = None
    for (side, run), items in groups.items():
        current = {int(x["query_id"]) for x in items}
        if current not in (set(RELEASE_IDS), historical_ids) or (scope and scope != current):
            raise ValueError("Every planned run must contain all five fixed tasks")
        scope = current
        if ("harbor" if side == "original" else "original", run) not in groups:
            raise ValueError("Every planned run needs both parity sides")

    runs, protocol = [], None
    for (side, run), items in sorted(groups.items()):
        attempts = []
        for item in items:
            entry = {"query_id": int(item["query_id"]), "attempted": False, "status": "missing_record"}
            path = root / item["record"]
            if path.is_file():
                entry["attempted"] = True
                try:
                    record = json.loads(path.read_text())
                    if record["query_id"] != entry["query_id"] or record["side"] != side:
                        raise ValueError("Controller record identity mismatch")
                    signature = {key: record[key] for key in PROTOCOL_FIELDS}
                    if protocol is None:
                        protocol = signature
                    if signature != protocol:
                        raise ValueError("Effective parity protocol differs across attempts")
                    if record.get("execution_status") != "completed" or not record.get("counts_complete"):
                        entry.update(status="excluded_infrastructure",
                                     failure_kind=record.get("failure_kind") or "incomplete_execution")
                    else:
                        details = json.loads((root / item["details"]).read_text())
                        if (not isinstance(details, dict) or not record.get("attempt_id")
                                or details.get("attempt_id") != record["attempt_id"]
                                or str(details.get("query_id")) != str(entry["query_id"])):
                            raise ValueError("Verifier reward belongs to a different attempt")
                        reward = float(details["reward"])
                        if not math.isfinite(reward) or not 0 <= reward <= 1:
                            raise ValueError("Invalid SoPR reward")
                        entry.update(status="scored", reward=reward)
                except (OSError, ValueError, KeyError, TypeError):
                    entry["status"] = "invalid_or_missing_evidence"
            attempts.append(entry)
        scored = [x["reward"] for x in attempts if x["status"] == "scored"]
        runs.append({"side": side, "run": run, "planned": len(items),
                     "attempted": sum(x["attempted"] for x in attempts),
                     "scored": len(scored), "unscored": len(items) - len(scored),
                     "excluded": sum(x["status"] == "excluded_infrastructure" for x in attempts),
                     "complete": len(scored) == len(items),
                     "mean": sum(scored) / len(items) if len(scored) == len(items) else None,
                     "attempts": attempts})
    complete = all(run["complete"] for run in runs)
    return {"complete": complete, "protocol": protocol, "runs": runs,
            "planned": sum(x["planned"] for x in runs),
            "attempted": sum(x["attempted"] for x in runs),
            "scored": sum(x["scored"] for x in runs),
            "excluded": sum(x["excluded"] for x in runs),
            "unscored": sum(x["unscored"] for x in runs)}


def main():
    parser = argparse.ArgumentParser(description="Reconcile every planned paired parity attempt")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(json.loads(args.plan.read_text()), args.plan.resolve().parent)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    if not result["complete"]:
        raise SystemExit("Incomplete parity evidence: run means withheld")


if __name__ == "__main__":
    main()
