"""Exact oracle for Basket Assembly (case_03).

The checker accepts a set of distinct bundle tickets whose unit-quantity
recipes exactly partition the required items, and scores the summed bundle
price (minimised). This is weighted set partitioning: one boolean per bundle,
each required item covered exactly once, minimise total price. Solved with
CP-SAT (single worker, fixed seed) on the normalised catalog, so direct and
mediated encodings share one formulation.
"""

from __future__ import annotations

from typing import Any

from benchmark.cores.case_03_basket_assembly import runtime_data
from ortools.sat.python import cp_model


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, list[str]]:
    documents = state["source_documents"]
    bundles = runtime_data.normalized_bundles(documents)
    items = runtime_data.requirement_items(documents)

    model = cp_model.CpModel()
    pick = {bundle: model.new_bool_var(bundle) for bundle in bundles}
    for item in items:
        model.add_exactly_one(
            pick[b] for b, row in bundles.items() if item in row["quantities"]
        )
    model.minimize(sum(row["price"] * pick[b] for b, row in bundles.items()))

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    if solver.solve(model) != cp_model.OPTIMAL:
        raise RuntimeError("basket assembly model not solved to optimality")
    return {"tickets": [b for b in documents["catalog_order"] if solver.value(pick[b])]}
