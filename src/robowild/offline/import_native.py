"""Add only independently scored native trajectories to the adapter package."""

import argparse
import json
from pathlib import Path
import runpy
import sys
from coverage_report import audit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from robowild.adapter import INDEX, SETUPS, TEMPLATE  # noqa: E402


def import_runs(runs, destination):
    validate = runpy.run_path(str(TEMPLATE / "tests/pilot.py"))["validate"]
    inventory = {
        (t, r): dict(mode=m, limit=INDEX[t]["limit"]) for t, r, m in SETUPS.values()
    }
    names = {(t, r): key for key, (t, r, _) in SETUPS.items()}
    pending = {}
    for run in runs:
        (t, r), result = audit(run, inventory)
        name = names[t, r]
        raw = (run / "trajectory.json").read_bytes()
        data = json.loads(raw)
        spec = dict(task=t, robot=r, mode=INDEX[t]["robots"][r], seed=0, version=1)
        validate(data, spec, INDEX[t]["limit"])
        if result["status"] != "verified" or set(data) != {"spec", "batches"}:
            raise ValueError(f"{name} requires a passing action-only replay")
        if name in pending:
            raise ValueError(f"Duplicate {name}")
        path = destination / (name + ".json")
        if path.exists() and path.read_bytes() != raw:
            raise FileExistsError(
                f"Review the changed trajectory for {name} before replacing it"
            )
        pending[name] = (path, raw, result)
    destination.mkdir(parents=True, exist_ok=True)
    manifest = destination / "manifest.json"
    entries = json.loads(manifest.read_text()) if manifest.exists() else {}
    for name, (path, raw, result) in pending.items():
        if not path.exists():
            with path.open("xb") as f:
                f.write(raw)
        entries[name] = dict(sha256=result["sha256"], steps=result["steps"])
    manifest.write_text(json.dumps(entries, sort_keys=True, indent=2) + "\n")
    return entries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    print(sorted(import_runs(args.runs, TEMPLATE.parent / "recordings")))
