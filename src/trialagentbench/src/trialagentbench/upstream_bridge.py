"""Export what the generator needs from TrialAgentBench, using TrialAgentBench's own code.

Usage: ``upstream_bridge.py [--participant-dir DIR] DATA OUT TASK_ID...``, run by ``uv`` with
upstream's packages installed. It is a separate process because upstream's package is itself
named ``trialagentbench`` and installs a ``trialagentbench`` command, so it cannot share an
environment with this adapter, whose package and command carry the same name.

``DATA`` holds the release files (``full/``, ``replay-bank/``, ``fixed-analyses/``). For every
task it writes ``OUT/<task_id>/``:

``workspace/``              the participant files exactly as upstream stages them for the agent
                            (``stage_participant_evidence``), the result template and the
                            reporting interface (``stage_numerical_result_template``,
                            ``stage_reporting_interface``)
``participant/``            the participant files alone, for the verifier's fresh runs
``grading_key_record.json`` the task's record of the release grading key, verbatim
``meta.json``               the upstream system prompt and first user message, target identifiers,
                            the evidence inventory (``participant_evidence_artifacts``) and the
                            reference quantities read from the public replay bank

With ``--participant-dir DIR`` it also writes what the parity agent uploads: the participant
asset catalog (verbatim) and, for every task, ``tasks/<task_id>/``, that task's participant
release as upstream loads it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from trialagentbench_verifier.artifacts.io import release_assets
from trialagentbench_verifier.evaluation.numerical import stage_reporting_interface
from trialagentbench_verifier.evaluation.replay_bank import load_replay_bank
from trialagentbench_verifier.resources.truth_recovery import (
    FIXED_ANALYSES,
    cell_from_row,
    reference_cell,
)

from trialagentbench.contracts.release.archive_safety import (
    materialized_release_archive,
)
from trialagentbench.execution_policy import TRIALEVAL_RELEASE_BUDGET_V1
from trialagentbench.release import (
    load_participant_release,
    load_trialeval_grading_key,
)
from trialagentbench.trialeval.agent import DEFAULT_MAX_TURNS, _build_system_prompt
from trialagentbench.trialeval.conditions import stage_numerical_result_template
from trialagentbench.trialeval.data import (
    discover_participant_items,
    load_visible_context,
    participant_evidence_artifacts,
    stage_participant_evidence,
)

EVALUATOR_CATALOG = "trialeval-evaluator.assets.json"
PARTICIPANT_CATALOG = "trialeval-participant.assets.json"
REPORTING_INTERFACE = "v1"
PROCEDURE_ASSISTANCE = "output_contract_only"
ANALYSIS_LANGUAGE = "python_r"


def worst_fixed_analysis_errors(path: Path, task_ids: set[str]) -> dict[str, float]:
    """Return, per task, the largest error among the release's public fixed analyses.

    Rows are read with upstream's ``cell_from_row`` at the declared economics. Upstream imputes a
    missing answer with ``max(no-effect error, worst model answer)``; model answers are not
    public, so the adapter substitutes the worst public fixed analysis.
    """
    worst: dict[str, float] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["task_id"] not in task_ids or row["model"] not in FIXED_ANALYSES:
                continue
            if (
                float(row["value_multiplier"]) != 1.0
                or float(row["cost_multiplier"]) != 1.0
            ):
                continue
            error = cell_from_row(row["model"], row).own_error
            if error is not None:
                worst[row["task_id"]] = max(error, worst.get(row["task_id"], 0.0))
    return worst


def export_task(
    task_id: str,
    *,
    item,
    record,
    bank,
    worst_fixed: float,
    out: Path,
) -> None:
    destination = out / task_id
    destination.mkdir(parents=True)
    stage_participant_evidence(item, destination / "participant")
    workspace = stage_participant_evidence(item, destination / "workspace")
    target_ids = tuple(item.task.get("target_ids", []))
    stage_numerical_result_template(workspace)
    stage_reporting_interface(workspace, target_ids, interface=REPORTING_INTERFACE)

    limits = TRIALEVAL_RELEASE_BUDGET_V1.code_execution
    system_prompt = _build_system_prompt(
        item,
        max_turns=DEFAULT_MAX_TURNS,
        procedure_assistance=PROCEDURE_ASSISTANCE,
        analysis_specification=item.analysis_specification,
        analysis_language=ANALYSIS_LANGUAGE,
        executor_limits=limits,
        reporting_interface=REPORTING_INTERFACE,
    )
    (destination / "grading_key_record.json").write_text(
        record.model_dump_json() + "\n", encoding="utf-8"
    )

    target = record.target
    records = bank.records[task_id]
    reference = reference_cell(record, records)
    references = []
    for replay in records:
        report = replay.routes[replay.reference_route_id]
        references.append(
            {
                "replay_index": replay.replay_index,
                "truth": replay.truth,
                "comparison": None
                if report is None
                else [report.estimate, report.lower, report.upper],
            }
        )
    targets = [
        {
            "target_id": row.target.binding.estimand_id,
            "effect_measure": row.target.binding.effect_measure,
            "credited": None
            if row.target.consequence is None
            else list(row.target.consequence.credited[0]),
        }
        for row in record.references
    ]
    meta = {
        "task_id": task_id,
        "title": item.task.get("title", task_id),
        "context": record.context,
        "system_prompt": system_prompt,
        "visible_context": load_visible_context(item),
        "wall_time_limit_seconds": TRIALEVAL_RELEASE_BUDGET_V1.wall_time_limit_seconds,
        "limits": json.loads(limits.model_dump_json()),
        "target_ids": list(target_ids),
        "reported_target_ids": list(record.reported_target_ids),
        "primary_target_id": target.binding.estimand_id,
        "targets": targets,
        "effect_measure": target.binding.effect_measure,
        "evidence_artifacts": [
            json.loads(row.model_dump_json())
            for row in participant_evidence_artifacts(item)
        ],
        "scale": target.reference_sampling_standard_deviation,
        "reference_error": reference.own_error,
        "worst_fixed_analysis_error": worst_fixed,
        "references": references,
    }
    (destination / "meta.json").write_text(
        json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )


def write_participant_slices(
    release: Path, sha256: str, task_ids: tuple[str, ...], out: Path
) -> None:
    """Write the participant asset catalog and each task's participant release."""
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(release / PARTICIPANT_CATALOG, out / PARTICIPANT_CATALOG)
    for task_id in task_ids:
        destination = out / "tasks" / task_id
        shutil.rmtree(destination, ignore_errors=True)
        with materialized_release_archive(
            release / PARTICIPANT_CATALOG, expected_sha256=sha256, task_ids=(task_id,)
        ) as materialized:
            shutil.copytree(
                load_participant_release(materialized.root).root, destination
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--participant-dir", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("task_ids", nargs="+")
    arguments = parser.parse_args()
    task_ids = tuple(arguments.task_ids)

    with tempfile.TemporaryDirectory(prefix="trialagentbench-release-") as folder:
        # Upstream's loaders refuse symbolic links, which a Hugging Face cache is made of; the
        # copy holds the files themselves. The replay bank's task archives are not needed here.
        data = Path(folder).resolve()
        shutil.copytree(
            arguments.data,
            data,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("tasks"),
        )
        release = data / "full"
        bank_manifest = hashlib.sha256(
            (data / "replay-bank" / "manifest.json").read_bytes()
        ).hexdigest()
        fixed_rows = data / "fixed-analyses" / "fixed_analysis_rows.csv"
        manifest = json.loads(
            (release / "release-set-manifest.json").read_text(encoding="utf-8")
        )
        digests = {row["filename"]: row["sha256"] for row in manifest["artifacts"]}
        bank = load_replay_bank(
            data / "replay-bank", expected_manifest_sha256=bank_manifest
        )
        worst = worst_fixed_analysis_errors(fixed_rows, set(task_ids))
        with (
            release_assets(release),
            materialized_release_archive(
                release / EVALUATOR_CATALOG,
                expected_sha256=digests[EVALUATOR_CATALOG],
                task_ids=task_ids,
            ) as materialized,
        ):
            items = discover_participant_items(
                materialized.root / "participant", task_ids=task_ids
            )
            key = load_trialeval_grading_key(
                materialized.root, expected_task_ids=task_ids
            )
            for task_id in task_ids:
                export_task(
                    task_id,
                    item=items[task_id],
                    record=key.for_task(task_id),
                    bank=bank,
                    worst_fixed=worst[task_id],
                    out=arguments.out_dir,
                )
            if arguments.participant_dir:
                write_participant_slices(
                    release,
                    digests[PARTICIPANT_CATALOG],
                    task_ids,
                    arguments.participant_dir,
                )


if __name__ == "__main__":
    main()
