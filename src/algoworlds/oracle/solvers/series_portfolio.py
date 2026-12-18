"""Exact oracle for Series Portfolio (case_16_series_bundle).

The checker reads one lot per title as a bit (1 = the lexicographically larger
lot id), scores per-title base values minus the per-title minimum, and adds
each series factor's adjustment table indexed by its member bits (first
position = most significant bit). Every factor's members lie within a window of
``max_span`` consecutive titles, so the unconstrained maximisation is solved
exactly by a Viterbi-style dynamic program whose state is the previous
``max_span - 1`` bits; each factor is charged at its last member position.
"""

from __future__ import annotations

from typing import Any

from benchmark.cores.case_16_series_bundle import runtime_data


def _window_gains(data: dict[str, Any], position: int, width: int) -> list[int]:
    """Gain of choosing bits for titles ``position-width .. position``.

    Index ``e`` encodes the window with title ``position - k`` at bit ``k``.
    """
    plain = data["plain_values"][position]
    collectible = data["collectible_values"][position]
    floor = min(plain, collectible)
    factors = [f for f in data["factors"] if f["positions"][-1] == position]
    gains = []
    for window in range(1 << (width + 1)):
        gain = (collectible if window & 1 else plain) - floor
        for factor in factors:
            code = 0
            for member in factor["positions"]:
                code = code << 1 | (window >> (position - member)) & 1
            gain += factor["adjustments"][code]
        gains.append(gain)
    return gains


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, list[str]]:
    data = runtime_data.normalized(state["source_documents"])
    width = data["max_span"] - 1
    mask = (1 << width) - 1

    best: dict[int, int] = {0: 0}
    back: list[dict[int, tuple[int, int]]] = []
    for position in range(len(data["choices"])):
        gains = _window_gains(data, position, width)
        nxt: dict[int, int] = {}
        links: dict[int, tuple[int, int]] = {}
        for prev, value in best.items():
            for bit in (0, 1):
                window = prev << 1 | bit
                cand = value + gains[window]
                key = window & mask
                if key not in nxt or cand > nxt[key]:
                    nxt[key] = cand
                    links[key] = (prev, bit)
        best = nxt
        back.append(links)

    key = max(best, key=lambda k: (best[k], -k))
    bits: list[int] = []
    for links in reversed(back):
        key, bit = links[key]
        bits.append(bit)
    bits.reverse()
    return {"lots": [pair[bit] for pair, bit in zip(data["choices"], bits)]}
