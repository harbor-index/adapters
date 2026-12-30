"""Rebuild the budget-revised Vision2Web parity manifest from public inputs, offline."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src/vision2web/data"
TIMINGS = ROOT / "validation/parity-build-times.json"
CATALOG_SHA256 = "d9395762962932c705c67e9efb4022e65d47ae8fca27532c0969941139653a9d"
TIMINGS_SHA256 = "f5883a86d1a0cff0f1e1e17c5c75fa66ed35ffb61ca4390c7c61533294cb9333"
PILOT = [
    "webpage/classic-clashes",
    "webpage/vouchercodes",
    "frontend/foerstergroup",
    "frontend/blackbeltacandelectric",
    "website/scenario",
]
QUOTAS = {"webpage": 5, "frontend": 4, "website": 1}


def pinned(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Pinned input changed: {path.name}")
    return json.loads(raw)


def original_pool(catalog):
    def rank(task):
        return hashlib.sha256(f"vision2web-parity-v1|20261120|{task['id']}".encode()).digest()

    for level in QUOTAS:
        rows = [row for row in catalog if row["level"] == level]
        if level == "webpage":
            for row in sorted(rows, key=rank)[:10]:
                yield {**row, "sampling_stratum": "level-wide"}
            continue
        rows.sort(
            key=lambda r: (r["num_test_cases"], r["workflow_steps"], len(r["prototypes"]), r["id"])
        )
        for i, name in enumerate(("lower", "middle", "higher")):
            group = rows[i * len(rows) // 3 : (i + 1) * len(rows) // 3]
            for row in sorted(group, key=rank)[: 2 if level == "frontend" else 1]:
                yield {**row, "sampling_stratum": name + "-case-count"}


def build():
    catalog = pinned(DATA / "catalog.json", CATALOG_SHA256)
    timing = pinned(TIMINGS, TIMINGS_SHA256)
    pool = list(original_pool(catalog["tasks"]))
    records = timing["records"]
    if set(records) != {r["id"] for r in pool} or not set(PILOT) <= records.keys():
        raise ValueError("Recorded durations do not cover the original selection")
    selected = set(PILOT)
    totals = {}
    for level, quota in QUOTAS.items():
        ids = [r["id"] for r in pool if r["level"] == level]
        candidates = sorted(set(ids) - selected, key=lambda k: (records[k]["seconds"], k))
        selected.update(candidates[: quota - len(selected.intersection(ids))])
        rows = [r for r in pool if r["level"] == level and r["id"] in selected]
        totals[level] = {
            "tasks": len(rows),
            "prototypes": sum(len(r["prototypes"]) for r in rows),
            "workflow_steps": sum(r["workflow_steps"] for r in rows),
            "scored_functional_cases": sum(r["num_test_cases"] for r in rows),
        }
    count = len(catalog["tasks"])
    return {
        "status": "Revised during the incomplete five-project pilot for a USD 200 budget",
        "selection_basis": "Retain all five pilots and fill level quotas by shortest public build duration. No local outcomes or reward scores were used to rank projects.",
        "catalog_sha256": CATALOG_SHA256,
        "dataset_revision": catalog["revision"],
        "upstream_revision": json.loads((DATA / "upstream-files.json").read_text())["revision"],
        "seed": 20261120,
        "ranking": "Original pool: SHA-256 of UTF-8 vision2web-parity-v1|20261120|<task_id>, ascending. Revisions preserve the original order.",
        "stratification": "Original pool: 10 L1; 2 L2 and 1 L3 per complexity third. Revised quotas: 5 L1, 4 L2, 1 L3; rank eligible additions by (public duration in seconds, task ID).",
        "timing_source": {
            "file": "validation/parity-build-times.json",
            "sha256": TIMINGS_SHA256,
            "model": timing["model"],
            "framework": timing["framework"],
            "scope": "Generation only, measured with a different model from the parity runs.",
        },
        "coverage": {"selected": len(selected), "full": count, "fraction": len(selected) / count},
        "summary": totals,
        "pilot_ids": PILOT,
        "reference_calibration_ids": [
            "webpage/recipecloud",
            "frontend/anomali",
            "website/filmmovement",
        ],
        "tasks": [row for row in pool if row["id"] in selected],
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
