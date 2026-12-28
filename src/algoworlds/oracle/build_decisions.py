"""Build and verify oracle final decisions for the AlgoWorlds Harbor adapter.

The upstream release ships each world's certified optimum but not an optimal
decision, so the oracle has to be reconstructed offline. Each task family has an
exact solver in ``oracle/solvers/<task_family_id>.py`` exposing::

    def solve(state: dict, record: dict) -> dict:
        '''Return a final decision (the submit tool's arguments).'''

``state`` is the model-hidden payload of one frozen instance (what upstream's
``load_frozen_state`` returns) and ``record`` is the world's manifest record.

Every decision is accepted only if upstream's own scorer
(``algoworlds.score_decision``) returns 1, i.e. it is feasible under the
family checker and its integer objective equals the certified optimum. The
verified decisions are written to ``oracle/decisions/<task_family_id>.json``
and are what the generated tasks' ``solution/`` replays.

This script runs against the *upstream* ``algoworlds`` package, not the adapter
(both are named ``algoworlds``). Use a separate environment with upstream at the
pinned commit and the solver dependencies from ``oracle/requirements.txt``::

    uv venv aw-venv -p 3.12
    VIRTUAL_ENV=aw-venv uv pip install -e /path/to/AlgoWorlds -r oracle/requirements.txt
    aw-venv/bin/python oracle/build_decisions.py --all                 # rebuild in place
    aw-venv/bin/python oracle/build_decisions.py --all --fresh --output-dir /tmp/rebuilt
    diff -r /tmp/rebuilt oracle/decisions                              # reproducibility check

``--fresh`` ignores previously written decisions, so the output is derived
entirely from this run. All solvers are deterministic; a fresh rebuild of all
240 worlds takes about three minutes and is byte-identical to ``oracle/decisions``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

from algoworlds import load_public_manifest, score_decision
from algoworlds.manifest import repository_root, resolve_artifact
from algoworlds.runtime import load_frozen_state

ORACLE_DIR = Path(__file__).resolve().parent
SOLVERS_DIR = ORACLE_DIR / "solvers"
DECISIONS_DIR = ORACLE_DIR / "decisions"


def _load_solver(family: str):
    path = SOLVERS_DIR / f"{family}.py"
    if not path.is_file():
        raise SystemExit(f"no solver for {family}: {path}")
    spec = importlib.util.spec_from_file_location(f"aw_oracle_{family}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def build(family: str, output_dir: Path, *, fresh: bool, world_ids: list[str] | None = None) -> int:
    manifest = load_public_manifest()
    root = repository_root()
    records = [
        r for r in manifest["algorithmic_worlds"] if r["task_family_id"] == family
    ]
    if not records:
        raise SystemExit(f"unknown task family: {family}")
    if world_ids:
        records = [r for r in records if r["algorithmic_world_id"] in set(world_ids)]

    solver = _load_solver(family)
    out_path = output_dir / f"{family}.json"
    decisions: dict[str, dict] = {}
    if out_path.is_file() and not fresh:
        decisions = json.loads(out_path.read_text(encoding="utf-8"))

    failures = 0
    for record in records:
        world_id = record["algorithmic_world_id"]
        state = load_frozen_state(resolve_artifact(root, record["instance_artifact"]))
        started = time.monotonic()
        try:
            decision = solver.solve(state, record)
        except Exception as exc:  # report and keep going
            print(f"FAIL  {world_id}: solver raised {exc!r}", flush=True)
            failures += 1
            continue
        elapsed = time.monotonic() - started
        flag = score_decision(world_id, decision)
        if flag == 1:
            decisions[world_id] = decision
            print(f"OK    {world_id}  ({elapsed:.1f}s)", flush=True)
        else:
            failures += 1
            print(f"FAIL  {world_id}: not exactly optimal ({elapsed:.1f}s)", flush=True)

    output_dir.mkdir(parents=True, exist_ok=True)
    ordered = {k: decisions[k] for k in sorted(decisions)}
    out_path.write_text(json.dumps(ordered, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    total = len([r for r in manifest["algorithmic_worlds"] if r["task_family_id"] == family])
    print(f"{family}: {len(decisions)}/{total} verified decisions -> {out_path}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--family", action="append", help="task family id (repeatable)")
    which.add_argument("--all", action="store_true", help="every task family")
    parser.add_argument("--world", action="append", default=[], help="limit to these world IDs")
    parser.add_argument("--output-dir", type=Path, default=DECISIONS_DIR)
    parser.add_argument("--fresh", action="store_true", help="do not merge previously written decisions")
    args = parser.parse_args()
    families = (
        sorted({r["task_family_id"] for r in load_public_manifest()["algorithmic_worlds"]})
        if args.all
        else args.family
    )
    failures = sum(
        build(family, args.output_dir.resolve(), fresh=args.fresh, world_ids=args.world or None)
        for family in families
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
