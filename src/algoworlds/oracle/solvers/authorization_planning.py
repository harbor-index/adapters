"""Exact oracle for Authorization Planning (upstream ``case_14_override``).

The checker's model (``runtime_data.recover_model``) is a layered DAG: one play
per stage, consecutive plays joined by an authorized edge with a handoff cost,
and the sum of the chosen plays' clearance residues must equal the required
residue modulo ``m``. The objective is ``sum(base + override adjustment) +
sum(handoff)``, minimised. This is a resource-constrained shortest path solved
exactly by dynamic programming over (play, residue mod m) states, layer by layer,
followed by a backtrack from the required residue at the last stage.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from benchmark.cores.case_14_override import runtime_data

INF = np.iinfo(np.int64).max // 4


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    model = runtime_data.recover_model(state["source_documents"])
    plays = model["plays"]
    groups = model["groups"]
    costs = model["handoff_costs"]
    modulus = model["checksum_modulus"]

    def shifted(values: np.ndarray, play: str) -> np.ndarray:
        """Distance vector after appending ``play`` (residue shift + node cost)."""
        node = plays[play]
        return np.roll(values, node["clearance_residue"]) + node["effective_cost"]

    start = np.full(modulus, INF, dtype=np.int64)
    start[0] = 0
    layers: list[dict[str, np.ndarray]] = []
    previous = {model["source_id"]: start}
    for group in groups:
        current: dict[str, np.ndarray] = {}
        for play in group:
            best = np.full(modulus, INF, dtype=np.int64)
            for pred in model["incoming"][play]:
                if pred in previous:
                    best = np.minimum(best, previous[pred] + costs[pred, play])
            current[play] = np.minimum(shifted(best, play), INF)
        layers.append(current)
        previous = current

    target = model["required_residue"]
    last = layers[-1]
    play = min(last, key=lambda p: (int(last[p][target]), p))
    value = int(last[play][target])
    if value >= INF:
        raise ValueError("no feasible package")

    chosen = [play]
    residue = target
    for index in range(len(groups) - 1, 0, -1):
        node = plays[play]
        before = value - node["effective_cost"]
        prior_residue = (residue - node["clearance_residue"]) % modulus
        pred = next(
            p
            for p in sorted(model["incoming"][play])
            if int(layers[index - 1][p][prior_residue]) + costs[p, play] == before
        )
        play, residue, value = pred, prior_residue, before - costs[pred, play]
        chosen.append(play)
    return {"plays": chosen[::-1]}
