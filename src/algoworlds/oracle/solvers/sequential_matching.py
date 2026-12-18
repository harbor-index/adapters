"""Exact oracle for Sequential Matching (upstream ``case_18_match_pairing``).

The checker (``runtime_data.matching_raw_cost``) scores a perfect matching as a
permutation ``a`` of right participants over the public left order: the sum of
``unary[i][a[i]]`` plus ``handoff[a[i-1]][a[i]]`` for consecutive left
positions, minus a constant normalization that does not change the argmin.
Because the left position equals the number of right participants used so far,
this is a Held-Karp dynamic program over (set of used rights, last right),
vectorised by subset size with numpy, followed by a backtrack.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from benchmark.cores.case_18_match_pairing import runtime_data

INF = np.iinfo(np.int64).max // 4


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    _left, _right, matrix, handoff_rows = runtime_data._sequential_problem(
        state["source_documents"]
    )
    q = len(matrix)
    unary = np.array([[cell[1] for cell in row] for row in matrix], dtype=np.int64)
    handoff = np.array(handoff_rows, dtype=np.int64)

    full = (1 << q) - 1
    masks = np.arange(1 << q, dtype=np.int64)
    popcount = np.zeros(1 << q, dtype=np.int64)
    for bit in range(q):
        popcount += (masks >> bit) & 1

    dp = np.full((1 << q, q), INF, dtype=np.int64)
    for column in range(q):
        dp[1 << column, column] = unary[0, column]
    for row in range(1, q):
        layer = masks[popcount == row]
        # best[m, j] = min over last of dp[m, last] + handoff[last, j]
        best = (dp[layer][:, :, None] + handoff[None, :, :]).min(axis=1)
        for column in range(q):
            free = (layer >> column) & 1 == 0
            source = layer[free]
            target = source | (1 << column)
            candidate = best[free, column] + unary[row, column]
            dp[target, column] = np.minimum(dp[target, column], candidate)

    last = int(np.argmin(dp[full]))
    assignment = [last]
    mask = full
    for row in range(q - 1, 0, -1):
        value = dp[mask, last] - unary[row, last]
        mask ^= 1 << last
        last = next(
            p
            for p in range(q)
            if mask >> p & 1 and dp[mask, p] + handoff[p, last] == value
        )
        assignment.append(last)
    assignment.reverse()
    return {"pairs": [matrix[row][column][0] for row, column in enumerate(assignment)]}
