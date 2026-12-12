"""Reconstruct the fixed action bundle from a complete Mind2Act dataset."""

from pathlib import Path
import shutil
import tempfile

from .adapter import task_name, validate_rows
from .common import HERE, contained, pins, read_json, verify_file, write_json


def manifest_for(rows):
    return {
        "schema": "mind2act.oracle-bundle.v1",
        "action_encoding": "native-normalized-14d-30hz",
        "evaluator_sha256": pins()["evaluator"]["sha256"],
        "column_order": [*[f"left_arm_{i}" for i in range(6)], "left_gripper",
                         *[f"right_arm_{i}" for i in range(6)], "right_gripper"],
        "entries": rows,
    }


def export_bundle(dataset, output_dir):
    """Validate the compact manifest and each 14D trajectory before exporting."""
    root = dataset.resolve(strict=True)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError("choose a new output directory for the oracle bundle")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=output_dir.parent, prefix=".oracle-stage-"))
    try:
        rows = []
        for item in read_json(HERE / "catalog.json")["entries"]:
            cell = item["cell"]
            name = task_name(item).split("/")[1]
            folder = contained(root, name + "/solution")
            source = contained(folder, "rows.json")
            provenance = read_json(contained(folder, "provenance.json"))
            if (provenance["cell"] != cell or provenance["instance_id"] != item["instance_id"]
                    or provenance["replay_uses_privileged_measurements"] is not False):
                raise ValueError(f"unexpected oracle provenance for {cell}")
            verify_file(source, provenance["rows_sha256"])
            count = len(read_json(source))
            validate_rows(source, count)
            entry = {"cell": cell, "instance_id": item["instance_id"], "rows_sha256": provenance["rows_sha256"],
                     "rows": count, "recorded_ticks": count * 4,
                     "spec_sha256": provenance["spec_sha256"], "source_spec_sha256": provenance["source_spec_sha256"],
                     "trajectory_kind": provenance["trajectory_kind"],
                     "generation_uses_privileged_measurements": provenance["generation_uses_privileged_measurements"]}
            entry["rows_path"] = cell.lower().replace("/", "-") + ".json"
            shutil.copyfile(source, contained(stage, entry["rows_path"]))
            rows.append(entry)
        write_json(stage / "manifest.json", manifest_for(rows))
        verify_file(stage / "manifest.json", pins()["oracles"]["manifest_sha256"])
        stage.rename(output_dir)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print(f"Verified and exported {len(rows)} fixed trajectories")
