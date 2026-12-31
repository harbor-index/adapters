"""Collect file artifacts from an independent, verification-disabled agent job."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from classeval.adapter import PARITY_IDS
from classeval.parity import scored_agent_exception


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="New directory for predictions and non-secret generation provenance")
    parser.add_argument("--task-ids", nargs="+", help="Explicit parity IDs for a smoke subset")
    parser.add_argument("--agent", help="Expected agent name")
    parser.add_argument("--agent-version", help="Expected pinned agent CLI version")
    parser.add_argument("--model", help="Expected exact model selector")
    args = parser.parse_args()
    expected = set(args.task_ids or PARITY_IDS)
    if not expected or expected - PARITY_IDS:
        parser.error("Task selection must be within the proposed parity set")

    predictions = {}
    provenance = {}
    for path in sorted(args.job.glob("*/result.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        exception_type = scored_agent_exception(row)
        if row.get("verifier_result") is not None or row["config"]["verifier"]["disable"] is not True:
            raise ValueError("Not an independent agent-only, verification-disabled job")
        task_name = row["task_name"].rsplit("/", 1)[-1]
        if not task_name.startswith("classeval-"):
            raise ValueError(f"Unexpected task: {task_name}")
        task_id = "ClassEval_" + task_name.split("-")[-1]
        if task_id in predictions or task_id not in expected:
            raise ValueError(f"Duplicate or unexpected task: {task_id}")
        info = row["agent_info"]
        actual = {
            "agent": info["name"], "agent_version": info["version"],
            "model": row["config"]["agent"].get("model_name"),
        }
        for field in actual:
            intended = getattr(args, field)
            if intended is not None and actual[field] != intended:
                raise ValueError(f"Unexpected {field} for {task_id}: {actual[field]}")

        manifest = json.loads((path.parent/"artifacts/manifest.json").read_text(encoding="utf-8"))
        candidates = [entry for entry in manifest if entry["source"] == "/app/solution.py"]
        if len(candidates) != 1 or candidates[0]["status"] != "ok":
            # A transfer failure is not a contestant score. Establish cause
            # before deciding whether a genuinely absent answer earns zero.
            raise ValueError(f"Unverified solution artifact for {task_id}")
        candidate = path.parent/"artifacts/app/solution.py"
        if (not candidate.is_file() or not candidate.resolve().is_relative_to(path.parent.resolve())
                or any(p.is_symlink() for p in (candidate, candidate.parent, candidate.parent.parent))):
            raise ValueError(f"Missing or invalid solution artifact for {task_id}")
        body = candidate.read_bytes()
        # Keep historical UTF-8 JSON shape when reversible; arbitrary file bytes
        # use a distinct base64 field. Neither path preprocesses Python.
        try:
            predictions[task_id] = {"task_id": task_id, "predict": [body.decode("utf-8")]}
            encoding = "utf-8"
        except UnicodeDecodeError:
            predictions[task_id] = {
                "task_id": task_id, "predict_base64": base64.b64encode(body).decode("ascii")
            }
            encoding = "base64"
        provenance[task_id] = {
            **actual,
            "trial_id": row["id"],
            "solution_sha256": hashlib.sha256(body).hexdigest(),
            "artifact_encoding": encoding,
            "scored_agent_exception": exception_type,
        }
    if set(predictions) != expected:
        raise ValueError(f"Incomplete original generation: missing={sorted(expected-set(predictions))}")
    # Never copy complete Harbor job config; it can include connection details.
    args.output.mkdir(parents=True, exist_ok=False)
    ordered = sorted(predictions, key=lambda task: int(task.split("_")[-1]))
    (args.output/"predictions.json").write_text(json.dumps([predictions[t] for t in ordered], indent=2),
                                                encoding="utf-8")
    (args.output/"generation_manifest.json").write_text(
        json.dumps({"kind": "independent-agent-only-file-artifact-collection",
                    "verifier_disabled": True, "original_scoring_not_yet_run": True,
                    "tasks": provenance}, indent=2), encoding="utf-8")
    print(f"Collected {len(ordered)} independent solution artifacts; no scores or credentials copied.")


if __name__ == "__main__":
    main()
