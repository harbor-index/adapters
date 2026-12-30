"""Verify an entire local release against the original reference audit."""

import argparse
import csv
import hashlib
import json
import tomllib
from collections import Counter
from pathlib import Path

from olymmath_lean.adapter import ROOT, load_records


def check(tasks, source):
    with (Path(__file__).parent / "selection.csv").open(encoding="utf-8") as f:
        audit = list(csv.DictReader(f))
    assert len(audit) == 150
    assert [x["id"] for x in audit] == [f"OlymMATH-LEAN-{i}" for i in range(150)]
    ids = [i for i, x in enumerate(audit) if x["reason"] == "candidate"]
    assert ids == json.loads((ROOT / "split.json").read_bytes())
    rows = load_records(source)
    assert set(rows) == {x.name for x in tasks.iterdir() if x.is_dir()}
    for i in ids:
        name = f"lean-{i}"
        task = tasks / name
        row = rows[name]
        cfg = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        assert cfg["metadata"]["source_id"] == audit[i]["id"]
        assert cfg["verifier"]["environment_mode"] == "separate"
        assert cfg["verifier"]["environment"]["network_mode"] == "no-network"
        proof = (task / "solution/reference.lean").read_bytes()
        assert hashlib.sha256(proof).hexdigest() == audit[i]["proof_sha256"]
        assert proof == row["formal_proof"].encode()
        statement = row["formal_statement"].encode()
        assert statement == (task / "tests/Goal.lean").read_bytes()
        assert statement in (task / "instruction.md").read_bytes()
        assert not any(
            proof in p.read_bytes()
            for p in task.rglob("*")
            if p.is_file() and "solution" not in p.relative_to(task).parts
        )
    print(
        len(rows), "verified tasks", dict(Counter(x["subject"] for x in rows.values()))
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    check(args.tasks, args.source)
