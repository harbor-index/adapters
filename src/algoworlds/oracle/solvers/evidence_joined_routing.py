"""Exact oracle for Evidence-Joined Routing (upstream case_20_evidence_join).

Upstream's ``join_sources`` joins the manifest, exception and tariff documents
into physical edges with positive cost and a residue delta. The checker accepts
any directed source-to-destination edge path with the required residue. The
physical graph is a layered DAG, so the optimum is a dynamic program in
topological order over states (node, residue mod modulus), vectorised over the
residue axis with numpy (np.roll applies an edge's residue shift). DAG paths
never repeat an edge, matching the checker's no-repeat rule.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

import numpy as np

from benchmark.cores.case_20_evidence_join.checker import checksum_parameters, join_sources

INF = np.int64(1 << 62)


def _topological_order(nodes: set[str], edges: list[dict[str, Any]]) -> list[str]:
    indegree = {node: 0 for node in nodes}
    successors: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        indegree[edge["head"]] += 1
        successors[edge["tail"]].append(edge["head"])
    ready = deque(sorted(node for node, degree in indegree.items() if degree == 0))
    order: list[str] = []
    while ready:
        node = ready.popleft()
        order.append(node)
        for head in successors[node]:
            indegree[head] -= 1
            if indegree[head] == 0:
                ready.append(head)
    if len(order) != len(nodes):
        raise RuntimeError("physical edge graph is not acyclic")
    return order


def solve(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    modulus, required = checksum_parameters(state)
    source = state["public"]["source"]
    destination = state["public"]["destination"]
    edges = join_sources(state)
    if sum(edge["cost"] for edge in edges) >= 1 << 61:
        raise RuntimeError("edge costs too large for int64 dynamic program")
    nodes = {source, destination} | {e["tail"] for e in edges} | {e["head"] for e in edges}
    outgoing: dict[str, list[int]] = defaultdict(list)
    for index, edge in enumerate(edges):
        outgoing[edge["tail"]].append(index)

    dist = {node: np.full(modulus, INF, dtype=np.int64) for node in nodes}
    via = {node: np.full(modulus, -1, dtype=np.int64) for node in nodes}
    dist[source][0] = 0
    for node in _topological_order(nodes, edges):
        for index in outgoing[node]:
            edge = edges[index]
            candidate = np.roll(dist[node], edge["residue_delta"]) + edge["cost"]
            better = candidate < dist[edge["head"]]
            dist[edge["head"]][better] = candidate[better]
            via[edge["head"]][better] = index
    if dist[destination][required] >= INF:
        raise RuntimeError("no required-residue path exists")

    path: list[str] = []
    node, residue = destination, required
    while (node, residue) != (source, 0):
        edge = edges[int(via[node][residue])]
        path.append(edge["edge_id"])
        node, residue = edge["tail"], (residue - edge["residue_delta"]) % modulus
    path.reverse()
    return {"edges": path}
