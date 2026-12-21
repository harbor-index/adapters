"""Canonical adapter entry point."""

import argparse
import json
from pathlib import Path

from .adapter import CLIENT_IMAGE, SIMULATOR_IMAGE, Mind2actAdapter, task_name
from .common import HERE, read_json


def parity_cells(output_dir, overwrite):
    """Resolve a five-instance split against the pinned catalog."""
    selection = read_json(HERE / "parity-selection.json")["entries"]
    catalog = read_json(HERE / "catalog.json")["entries"]
    entries = {e["cell"]: e for e in catalog}
    cells = [e["cell"] for e in selection]
    if len(set(cells)) != 5 or len(cells) != 5 or len(entries) != len(catalog):
        raise ValueError("invalid parity selection or duplicate catalog cells")
    for expected in selection:
        entry = entries.get(expected["cell"])
        if entry is None or any(
            entry[k] != expected[k] for k in ("instance_id", "spec_sha256")
        ):
            raise ValueError("parity instance or public layout changed")
        if (
            entry.get("runtime_spec_sha256", entry["spec_sha256"])
            != expected["runtime_spec_sha256"]
        ):
            raise ValueError("parity runtime layout changed")
    # Check the entire split before staging a single replacement. The adapter
    # verifies each ownership marker (including the version) in a second preflight.
    expected_names = {task_name(entries[cell]).split("/")[1] for cell in cells}
    if output_dir.is_symlink():
        raise ValueError("refusing a symlink output directory")
    if output_dir.exists():
        for folder in output_dir.iterdir():
            if folder.is_symlink():
                raise ValueError("unexpected symlink in the parity output directory")
            if not folder.is_dir():
                continue
            if not overwrite or folder.name not in expected_names:
                raise ValueError(
                    "use a fresh directory or --overwrite with only the selected parity tasks"
                )
            manifest = folder / "task.toml"
            if manifest.is_symlink() or not manifest.is_file():
                raise ValueError(
                    "expected a generated task.toml in every parity directory"
                )
    return cells


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate the selected public Mind2Act train tasks for Harbor."
    )
    parser.add_argument(
        "--output-dir",
        help="default: datasets/mind2act or datasets/mind2act-parity for --split parity",
    )
    parser.add_argument(
        "--package",
        required=True,
        help="public data package prepared with mind2act-prepare data",
    )
    parser.add_argument(
        "--oracle-dir",
        default="release/oracles",
        help="fixed actions from fetch (default release/oracles)",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--split", choices=("all", "parity"), default="all")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="TASK/difficulty cells or complete mind2act/task names",
    )
    parser.add_argument(
        "--catalog",
        help="explicit selection catalog; defaults to the bundled 90-cell selection",
    )
    parser.add_argument("--client-image", default=CLIENT_IMAGE)
    parser.add_argument("--simulator-image", default=SIMULATOR_IMAGE)
    parser.add_argument("--agent-timeout-s", type=float, default=1800)
    args = parser.parse_args(argv)
    split = vars(args).pop("split")
    if args.output_dir is None:
        args.output_dir = (
            "datasets/mind2act-parity" if split == "parity" else "datasets/mind2act"
        )
    try:
        if split == "parity":
            if args.task_ids or args.catalog or args.limit is not None:
                parser.error(
                    "--split parity uses a fixed selection, omit --task-ids, --catalog and --limit"
                )
            args.task_ids = parity_cells(Path(args.output_dir), args.overwrite)
        outputs = Mind2actAdapter(**vars(args)).run()
    except (ValueError, OSError, KeyError, RecursionError) as exc:
        parser.exit(2, f"mind2act: {exc}\n")
    print(json.dumps({"generated": len(outputs), "tasks": outputs}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
