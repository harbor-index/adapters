"""Reject survivor-only means for the predeclared six-task paired evaluation."""
import argparse
import json
import math
from pathlib import Path
from uuid import UUID

from .registry import PROPOSED_PARITY_TASK_IDS, SCENARIO_BY_TASK_ID
from .pins import PINS


PROPOSED_MODEL = "gpt-4o-mini-2024-07-18"
PROPOSED_ROUNDS = 3


def cohort_summary(rows, rounds, *, model_name=PROPOSED_MODEL):
    """Each row is keyed by task and predeclared round and contains actual receipts.

    The native score is the independent measured score, not an agent self-report.
    Harbor score/validity come directly from its trial result.json.
    """
    if type(rounds) is not int or rounds < 1:
        raise ValueError("Positive planned round count required")
    expected = {(task, round_) for task in PROPOSED_PARITY_TASK_IDS
                for round_ in range(1, rounds + 1)}
    results = {}
    seen_harbor_trials = set()
    seen_native_runs = set()
    for row in rows:
        key = (row["task_id"], row["round"])
        if type(row["round"]) is not int or key not in expected or key in results:
            raise ValueError(f"Unexpected or duplicate pair {key}")
        results[key] = row
        for raw_id, seen, label in (
            ((row.get("harbor_result") or {}).get("id"), seen_harbor_trials, "Harbor trial"),
            ((row.get("native_receipt") or {}).get("run_id"), seen_native_runs, "native run"),
        ):
            if not isinstance(raw_id, str):
                continue
            try:
                receipt_id = UUID(raw_id)
            except ValueError:
                continue
            if receipt_id in seen:
                raise ValueError(f"Duplicate {label} id: {receipt_id}")
            seen.add(receipt_id)
    incomplete = []
    native_scores, harbor_scores = [], []
    for key in sorted(expected):
        row = results.get(key)
        if row is None:
            incomplete.append((*key, "missing_pair"))
            continue
        native, harbor = row.get("native_receipt") or {}, row.get("harbor_result") or {}
        if (native.get("valid") is not True or native.get("fresh_report") is not True
                or native.get("native_exit_code") != 0 or native.get("query_requests", 0) < 1
                or native.get("provider_failed") is not False
                or native.get("unattributed_runner_failure") is not False):
            incomplete.append((*key, "invalid_native_receipt"))
            continue
        try:
            UUID(native.get("run_id", ""))
        except (ValueError, TypeError, AttributeError):
            incomplete.append((*key, "invalid_native_run_id"))
            continue
        if native.get("scenario_fingerprint") != PINS[SCENARIO_BY_TASK_ID[key[0]].scenario_id]:
            incomplete.append((*key, "wrong_native_scenario"))
            continue
        if native.get("model_name") != model_name:
            incomplete.append((*key, "wrong_native_model"))
            continue
        try:
            UUID(harbor.get("id", ""))
        except (ValueError, TypeError, AttributeError):
            incomplete.append((*key, "invalid_harbor_trial_id"))
            continue
        if (harbor.get("reward_valid") is not True
                or harbor.get("task_name") != SCENARIO_BY_TASK_ID[key[0]].registry_name):
            incomplete.append((*key, "invalid_harbor_receipt"))
            continue
        agent_cfg = (harbor.get("config") or {}).get("agent") or {}
        if ((harbor.get("agent_info") or {}).get("name") != "agencybench-controller"
                or (agent_cfg.get("kwargs") or {}).get("inner_agent", "sii") != "sii"
                or agent_cfg.get("model_name") != model_name):
            incomplete.append((*key, "not_planned_sii_controller"))
            continue
        scores = [row.get("native_measured_score"),
                  ((harbor.get("verifier_result") or {}).get("rewards") or {}).get("reward")]
        if any(type(score) not in (float, int) or not math.isfinite(score)
               or score < 0 or score > 1 for score in scores):
            incomplete.append((*key, "missing_or_invalid_score"))
            continue
        native_scores.append(scores[0])
        harbor_scores.append(scores[1])
    complete = not incomplete
    return {"complete": complete, "planned_pairs": len(expected), "valid_pairs": len(native_scores),
            "incomplete_pairs": incomplete,
            "native_mean": sum(native_scores) / len(expected) if complete else None,
            "harbor_mean": sum(harbor_scores) / len(expected) if complete else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    if type(manifest.get("rounds")) is not int or manifest["rounds"] != PROPOSED_ROUNDS:
        parser.error(f"The predeclared proposal has exactly {PROPOSED_ROUNDS} rounds")
    if manifest.get("model_name") != PROPOSED_MODEL:
        parser.error(f"The predeclared proposal uses {PROPOSED_MODEL}")
    summary = cohort_summary(manifest["pairs"], PROPOSED_ROUNDS, model_name=PROPOSED_MODEL)
    print(json.dumps(summary, indent=2))
    return 0 if summary["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
