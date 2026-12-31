"""Frozen, outcome-independent proposed parity selection."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from .sources import DATASET_COMMIT

SELECTION_REVISION = "geoprobe-parity-v1"
SANITY_STRATA = [
    ("vlm_motion_fixed", "object_motion"),
    ("vlm_intrinsics", "camera_intrinsics"),
    ("vlm_pose", "mixed"),
    ("vlm_depth", "sparse_camera_z"),
    ("vlm_reference", "taller"),
]


def proposed_selection(cases: list[dict]) -> dict:
    groups = defaultdict(list)
    for case in cases:
        groups[(case["benchmark"], case["task_family"])].append(case["sample_id"])
    strata = []
    chosen = {}
    for (benchmark, family), candidates in sorted(groups.items()):
        sample = min(candidates, key=lambda value: hashlib.sha256(
            f"{SELECTION_REVISION}:{value}".encode()).hexdigest())
        chosen[(benchmark, family)] = sample
        strata.append({"benchmark": benchmark, "task_family": family,
                       "population": len(candidates), "sample_id": sample})
    return {"status": "proposed_not_team_approved", "selection_revision": SELECTION_REVISION,
            "dataset_commit": DATASET_COMMIT,
            "method": "One minimum SHA256(geoprobe-parity-v1:sample_id) per (benchmark, task_family); no answers or scores used",
            "parity_ids": sorted(chosen.values()),
            "sanity_ids": sorted(chosen[key] for key in SANITY_STRATA), "strata": strata}


def select_split(cases: list[dict], split: str) -> list[dict]:
    if split == "full":
        return cases
    if split not in {"parity", "sanity"}:
        raise ValueError(f"Unknown split: {split}")
    manifest = json.loads((Path(__file__).parent / "parity-selection.json").read_text())
    if manifest != proposed_selection(cases):
        raise ValueError("Frozen parity selection no longer matches the pinned catalog")
    selected = set(manifest[f"{split}_ids"])
    return [case for case in cases if case["sample_id"] in selected]
