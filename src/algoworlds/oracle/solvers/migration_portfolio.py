"""Exact oracle for Migration Portfolio (upstream ``case_21_fixed_charge_migration``).

The checker (``runtime_data.portfolio_breakdown``) charges, for one package per
group, the sum of base costs plus the fixed charge of every support domain
required by some chosen package, minus a constant offset (``+1``). This is an
uncapacitated fixed-charge selection solved exactly as a HiGHS MIP (single
thread, fixed seed, zero gap): binary ``x[p]`` with exactly one per group,
binary ``y[d] >= x[p]`` for each domain ``d`` that ``p`` requires, minimising
``sum base*x + sum charge*y``. The proven optimum is checked against the
certificate.
"""

from __future__ import annotations

import json
from typing import Any

import highspy
from algoworlds.manifest import repository_root, resolve_artifact
from benchmark.cores.case_21_fixed_charge_migration import runtime_data


def _certified_optimum(record: dict[str, Any]) -> int:
    path = resolve_artifact(repository_root(), record["certificate_artifact"])
    return int(json.loads(path.read_text(encoding="utf-8"))["certified_optimum"])


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    documents = state["source_documents"]
    packages = runtime_data.recover_packages(documents)
    groups = runtime_data.packages_by_group(documents)
    charges = {row["domain_id"]: row["fixed_charge"] for row in documents["support_policy"]}
    constant = 1 - documents["objective_offset"]

    h = highspy.Highs()
    for option, value in (
        ("output_flag", False),
        ("threads", 1),
        ("random_seed", 0),
        ("mip_rel_gap", 0.0),
        ("mip_abs_gap", 0.0),
        ("time_limit", 300.0),
    ):
        h.setOptionValue(option, value)
    x = {p: h.addBinary(obj=row["base_cost"]) for p, row in packages.items()}
    y = {d: h.addBinary(obj=charge) for d, charge in charges.items()}
    for group in groups:
        h.addConstr(sum(x[p] for p in group) == 1)
    for p, row in packages.items():
        for domain in row["support_domains"]:
            h.addConstr(y[domain] - x[p] >= 0)
    h.run()
    if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        raise RuntimeError("HiGHS did not prove optimality")
    objective = round(h.getInfo().objective_function_value) + constant
    if objective != _certified_optimum(record):
        raise RuntimeError(f"proven optimum {objective} differs from certificate")
    chosen = [p for group in groups for p in group if h.variableValue(x[p]) > 0.5]
    return {"packages": chosen}
