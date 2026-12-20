"""Exact oracle for Station Siting (case_07).

The checker reads one site per zone as a bit (option 0/1), caps the number of
option-1 sites at ``max_extended_sites``, and scores covered pair rewards minus
operating costs, offset by a frozen per-instance baseline (a constant, so it
does not affect the argmax). Using upstream's own normalisation of both
encodings into (costs, banded pair factors), the model has one boolean per
zone and one indicator per pair factor that may fire only when both endpoint
zones take the factor's options; CP-SAT maximises rewards minus costs.
"""

from __future__ import annotations

from typing import Any

from benchmark.cores.case_07_station_siting import runtime_data
from ortools.sat.python import cp_model


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, list[str]]:
    site_ids, costs, edges = runtime_data._semantic_arrays(state)
    capacity = state["public"]["max_extended_sites"]

    model = cp_model.CpModel()
    bits = [model.new_bool_var(f"z{i}") for i in range(len(site_ids))]
    model.add(sum(bits) <= capacity)

    def literal(index: int, option: int) -> cp_model.IntVar:
        return bits[index] if option else bits[index].Not()

    gains = []
    for left, right, left_option, right_option, reward in edges:
        fired = model.new_bool_var(f"e{left}_{right}")
        model.add_implication(fired, literal(left, left_option))
        model.add_implication(fired, literal(right, right_option))
        gains.append(reward * fired)
    unary = sum(c0 + (c1 - c0) * bit for (c0, c1), bit in zip(costs, bits))
    model.maximize(sum(gains) - unary)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    if solver.solve(model) != cp_model.OPTIMAL:
        raise RuntimeError("station siting model not solved to optimality")
    return {"sites": [pair[solver.value(bit)] for pair, bit in zip(site_ids, bits)]}
