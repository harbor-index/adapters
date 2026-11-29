"""Exact oracle for Machine Layout (upstream case_17_machine_layout).

The slots lie on a unit-spaced line, so the pairwise term of an assignment
equals the sum, over the n-1 gaps between consecutive slots, of the throughput
crossing that gap: sum_k cut(S_k), where S_k is the set of machines placed in
the first k line positions. With settlement adjustments this gives an exact
subset dynamic program

    dp[T] = cut(T) + min_{m in T} (dp[T - m] + settle[m][slot at |T| - 1])

over all 2^n machine subsets (n <= 20). Arithmetic uses Python integers because
the throughputs and adjustments exceed 64 bits. The checker's constant
``flow_normalization_offset`` does not affect the argmin.
"""

from __future__ import annotations

from typing import Any

from benchmark.cores.case_17_machine_layout import runtime_data


def _line_order(slots: list[str], distances: dict[tuple[str, str], int]) -> list[str]:
    """Return the slots sorted by line position, checking the unit-line metric."""

    def dist(a: str, b: str) -> int:
        return 0 if a == b else distances[tuple(sorted((a, b)))]

    anchor = slots[0]
    end = max(slots, key=lambda s: dist(anchor, s))
    position = {s: dist(end, s) for s in slots}
    if sorted(position.values()) != list(range(len(slots))) or any(
        dist(a, b) != abs(position[a] - position[b]) for a in slots for b in slots
    ):
        raise ValueError("slot distances are not a unit-spaced line")
    return sorted(slots, key=position.__getitem__)


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    machines = [row["machine_id"] for row in state["machines"]]
    slots = [row["slot_id"] for row in state["slots"]]
    n = len(machines)
    order = _line_order(slots, runtime_data.distance_lookup(state))
    flows = runtime_data.flow_lookup(state)
    settlement = runtime_data.settlement_lookup(state)

    flow = [[0] * n for _ in range(n)]
    for i, a in enumerate(machines):
        for j, b in enumerate(machines):
            if i != j:
                flow[i][j] = flows.get(tuple(sorted((a, b))), 0)
    settle = [[settlement[m, slot] for slot in order] for m in machines]
    degree = [sum(row) for row in flow]

    # cut(T) = sum_{i in T} deg(i) - 2 * internal(T); grown one low bit at a time.
    full = (1 << n) - 1
    cut = [0] * (full + 1)
    internal = [0] * (full + 1)
    deg_sum = [0] * (full + 1)
    for subset in range(1, full + 1):
        low = (subset & -subset).bit_length() - 1
        rest = subset & (subset - 1)
        link = 0
        bits = rest
        row = flow[low]
        while bits:
            j = (bits & -bits).bit_length() - 1
            link += row[j]
            bits &= bits - 1
        internal[subset] = internal[rest] + link
        deg_sum[subset] = deg_sum[rest] + degree[low]
        cut[subset] = deg_sum[subset] - 2 * internal[subset]
    del internal, deg_sum

    best = [0] * (full + 1)
    choice = [0] * (full + 1)
    for subset in range(1, full + 1):
        position = subset.bit_count() - 1
        best_value = None
        best_machine = -1
        bits = subset
        while bits:
            m = (bits & -bits).bit_length() - 1
            value = best[subset ^ (1 << m)] + settle[m][position]
            if best_value is None or value < best_value:
                best_value, best_machine = value, m
            bits &= bits - 1
        best[subset] = cut[subset] + best_value
        choice[subset] = best_machine

    assignment: dict[str, str] = {}
    subset = full
    while subset:
        m = choice[subset]
        assignment[machines[m]] = order[subset.bit_count() - 1]
        subset ^= 1 << m
    return {"assignment": assignment}
