"""Canonical adapter entry point."""

import argparse
import json
from pathlib import Path

from .adapter import CLIENT_IMAGE, SIMULATOR_IMAGE, Mind2actAdapter
from .common import HERE, read_json


def parity_cells():
    """Resolve only the five preregistered layouts in the bundled public catalog."""
    selection = read_json(HERE / "parity-selection.json")["entries"]
    catalog = read_json(HERE / "catalog.json")["entries"]
    entries = {e["cell"]: e for e in catalog}
    cells = [e["cell"] for e in selection]
    if len(set(cells)) != 5 or len(cells) != 5 or len(entries) != len(catalog):
        raise ValueError("invalid parity selection or duplicate catalog cells")
    for expected in selection:
        entry = entries.get(expected["cell"])
        if entry is None or any(entry[k] != expected[k] for k in ("instance_id", "spec_sha256")):
            raise ValueError("parity instance or public layout changed")
        if entry.get("runtime_spec_sha256", entry["spec_sha256"]) != expected["runtime_spec_sha256"]:
            raise ValueError("parity runtime layout changed")
    return cells


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate the selected public Mind2Act train tasks for Harbor.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--package", required=True, help="public data package prepared with mind2act-prepare data")
    parser.add_argument("--oracle-dir", required=True, help="directory of fixed action rows and manifest.json")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--split", choices=("all", "parity"), default="all")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+", help="TASK/difficulty cells or complete mind2act/task names")
    parser.add_argument("--catalog", help="explicit selection catalog; defaults to the bundled 90-cell selection")
    parser.add_argument("--client-image", default=CLIENT_IMAGE)
    parser.add_argument("--simulator-image", default=SIMULATOR_IMAGE)
    parser.add_argument("--agent-timeout-s", type=float, default=1800)
    args = parser.parse_args(argv)
    split = vars(args).pop("split")
    try:
        if split == "parity":
            if args.task_ids or args.catalog or args.limit is not None:
                parser.error("--split parity uses a fixed selection, omit --task-ids, --catalog and --limit")
            if any(Path(args.output_dir).glob("*/task.toml")):
                parser.error("--split parity requires a fresh output directory to avoid mixed datasets")
            args.task_ids = parity_cells()
        outputs = Mind2actAdapter(**vars(args)).run()
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"mind2act: {exc}\n")
    print(json.dumps({"generated": len(outputs), "tasks": outputs}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
