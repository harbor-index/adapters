"""Exact oracle for Fleet Dispatch (upstream case_19_fleet_dispatch).

Capacitated assignment with activation costs, solved with CP-SAT:
x[v, j] = 1 iff job j rides vehicle v, y[v] = 1 iff vehicle v carries any job,
each job on exactly one vehicle, sum_j load_j * x[v, j] <= capacity_v * y[v],
and y[v] <= sum_j x[v, j] so y marks exactly the used vehicles.

Costs exceed 64 bits, so the exact raw objective is pinned to the certified
optimum (certificate value + upstream ``objective_normalization``) through a
limb-wise equality with carry variables, while a right-shifted copy of the
objective is minimised to guide the search. Any feasible solution therefore
has exactly the certified raw cost.

Unlike the other families' solvers, this one does not prove optimality on its
own: it searches for an assignment whose cost equals the certificate's
optimum. That is sufficient for the oracle because every decision is accepted
only if upstream's ``score_decision`` returns 1.
"""

from __future__ import annotations

import json
from typing import Any

from algoworlds.manifest import repository_root, resolve_artifact
from ortools.sat.python import cp_model

from benchmark.cores.case_19_fleet_dispatch import runtime_data

LIMB_BITS = 40
GUIDE_BITS = 52


def _certified_optimum(record: dict[str, Any]) -> int:
    path = resolve_artifact(repository_root(), record["certificate_artifact"])
    certificate = json.loads(path.read_text(encoding="utf-8"))
    return int(certificate["certified_optimum"])


def _add_exact_sum(
    model: cp_model.CpModel, terms: list[tuple[int, cp_model.IntVar]], target: int
) -> None:
    """Constrain sum(coef * bool) == target exactly using base-2^LIMB_BITS limbs."""
    base = 1 << LIMB_BITS
    mask = base - 1
    top = max(target, sum(coef for coef, _ in terms)).bit_length()
    carry: cp_model.LinearExprT = 0
    carry_bound = 0
    for limb in range(top // LIMB_BITS + 1):
        shift = limb * LIMB_BITS
        parts = [((coef >> shift) & mask, var) for coef, var in terms]
        limb_max = sum(c for c, _ in parts) + carry_bound
        carry_bound = limb_max // base
        next_carry = model.NewIntVar(0, carry_bound, f"carry_{limb}")
        model.Add(
            sum(c * var for c, var in parts if c) + carry
            == ((target >> shift) & mask) + base * next_carry
        )
        carry = next_carry
    model.Add(carry == 0)


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    documents = state["source_documents"]
    vehicles = list(documents["vehicle_order"])
    jobs = list(documents["job_order"])
    routes = runtime_data.normalized_routes(documents)
    contracts = runtime_data.contract_index(documents)
    loads = runtime_data.job_index(documents)
    target = _certified_optimum(record) + runtime_data.objective_normalization(state)

    model = cp_model.CpModel()
    x = {(v, j): model.NewBoolVar(f"x_{v}_{j}") for v in vehicles for j in jobs}
    y = {v: model.NewBoolVar(f"y_{v}") for v in vehicles}
    for j in jobs:
        model.AddExactlyOne(x[v, j] for v in vehicles)
    for v in vehicles:
        model.Add(
            sum(loads[j]["load"] * x[v, j] for j in jobs) <= contracts[v]["capacity"] * y[v]
        )
        model.Add(y[v] <= sum(x[v, j] for j in jobs))

    terms = [(routes[key], var) for key, var in x.items()]
    terms += [(contracts[v]["fixed_contract_cost"], y[v]) for v in vehicles]
    _add_exact_sum(model, terms, target)
    shift = max(0, sum(c for c, _ in terms).bit_length() - GUIDE_BITS)
    model.Minimize(sum((c >> shift) * var for c, var in terms))

    solver = cp_model.CpSolver()
    # Single worker: deterministic search, so rebuilds are byte-identical.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_time_in_seconds = 600
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT found no certified-optimal dispatch: {solver.StatusName(status)}")
    return {"assignment": {j: next(v for v in vehicles if solver.Value(x[v, j])) for j in jobs}}
