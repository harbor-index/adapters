"""Reconstruct the fixed action bundle from a complete Mind2Act dataset."""

import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from .adapter import task_name, validate_rows
from .common import HERE, contained, pins, read_json, verify_file, write_json


def manifest_for(rows):
    return {
        "schema": "mind2act.oracle-bundle.v1",
        "action_encoding": "native-normalized-14d-30hz",
        "evaluator_sha256": pins()["evaluator"]["sha256"],
        "column_order": [
            *[f"left_arm_{i}" for i in range(6)],
            "left_gripper",
            *[f"right_arm_{i}" for i in range(6)],
            "right_gripper",
        ],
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
            if (
                provenance["cell"] != cell
                or provenance["instance_id"] != item["instance_id"]
                or provenance["replay_uses_privileged_measurements"] is not False
            ):
                raise ValueError(f"unexpected oracle provenance for {cell}")
            verify_file(source, provenance["rows_sha256"])
            count = len(read_json(source))
            validate_rows(source, count)
            entry = {
                "cell": cell,
                "instance_id": item["instance_id"],
                "rows_sha256": provenance["rows_sha256"],
                "rows": count,
                "recorded_ticks": count * 4,
                "spec_sha256": provenance["spec_sha256"],
                "source_spec_sha256": provenance["source_spec_sha256"],
                "trajectory_kind": provenance["trajectory_kind"],
                "generation_uses_privileged_measurements": provenance[
                    "generation_uses_privileged_measurements"
                ],
            }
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


def verify_oracles(root):
    """Check the pinned manifest and the contents it describes, including cached copies."""
    verify_file(root / "manifest.json", pins()["oracles"]["manifest_sha256"])
    entries = read_json(root / "manifest.json")["entries"]
    names = {r["rows_path"] for r in entries}
    if (
        len(entries) != 90
        or len(names) != 90
        or {p.name for p in root.iterdir()} != names | {"manifest.json"}
    ):
        raise ValueError("expected exactly 90 oracle files and their manifest")
    for item in entries:
        path = contained(root, item["rows_path"])
        verify_file(path, item["rows_sha256"])
        validate_rows(path, item["rows"])


def install_archive(path, output):
    """Install only the verified files named in the pinned manifest."""
    pin = pins()["oracles"]
    verify_file(path, pin["archive_sha256"])
    if output.is_symlink():
        raise ValueError("the oracle output must be a dedicated directory")
    if output.exists():
        verify_oracles(output)
        return
    stage = Path(tempfile.mkdtemp(prefix=".oracle-stage-", dir=output.parent))
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) != 91 or len(set(archive.namelist())) != 91:
                raise ValueError(
                    "incorrect oracle archive length or duplicate filenames"
                )
            for info in entries:
                if (
                    info.is_dir()
                    or "/" in info.filename
                    or info.file_size > 2 * 1024 * 1024
                    or stat.S_ISLNK(info.external_attr >> 16)
                ):
                    raise ValueError("unexpected file in the oracle archive")
                dest = contained(stage, info.filename)
                dest.write_bytes(archive.read(info))
        verify_oracles(stage)
        stage.rename(output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
