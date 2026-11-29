"""Exact oracle for Transit Routing (upstream case_01_subway_transfers).

The route picks one leg per stage; cost is travel time plus the directed
transfer cost between consecutive legs' lines, subject to the ticket-residue
checksum. A stage-by-stage dynamic program over states (line of the last leg,
residue sum mod checksum_modulus) is exact. The constant objective offset does
not change the argmin. Upstream's own checker parser builds the problem so leg
lines (direct or platform-mediated) are resolved exactly as when scoring.
"""

from __future__ import annotations

from typing import Any

from benchmark.cores.case_01_subway_transfers import checker

State = tuple[str, int]


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    problem = checker._build_problem(state)
    modulus = problem.checksum_modulus
    # best[(line, residue)] = (cost, legs so far)
    best: dict[State, tuple[int, list[str]]] = {}
    for row in problem.stages[0]:
        key = (problem.line_by_leg[row["leg_id"]], row["ticket_residue"] % modulus)
        candidate = (row["travel_time"], [row["leg_id"]])
        if key not in best or candidate[0] < best[key][0]:
            best[key] = candidate
    for rows in problem.stages[1:]:
        layer: dict[State, tuple[int, list[str]]] = {}
        for (line, residue), (cost, legs) in best.items():
            for row in rows:
                next_line = problem.line_by_leg[row["leg_id"]]
                key = (next_line, (residue + row["ticket_residue"]) % modulus)
                value = cost + row["travel_time"] + problem.transfer_cost[line, next_line]
                if key not in layer or value < layer[key][0]:
                    layer[key] = (value, legs + [row["leg_id"]])
        best = layer
    finals = [entry for (_, residue), entry in best.items() if residue == problem.required_ticket_residue]
    if not finals:
        raise RuntimeError("no checksum-legal route exists")
    return {"legs": min(finals, key=lambda entry: entry[0])[1]}
