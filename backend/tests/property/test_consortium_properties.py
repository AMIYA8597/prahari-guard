"""Hypothesis differential property tests comparing DSU against NetworkX (T-CON-02)."""

from __future__ import annotations

import networkx as nx
from hypothesis import given, settings
from hypothesis.strategies import integers, lists, tuples

from prahari.domain.consortium import DSU


@settings(max_examples=50)
@given(
    n_nodes=integers(min_value=1, max_value=30),
    edges=lists(
        tuples(integers(min_value=0, max_value=29), integers(min_value=0, max_value=29)), max_size=50
    ),
)
def test_dsu_components_equal_networkx_t_con_02(
    n_nodes: int,
    edges: list[tuple[int, int]],
) -> None:
    """T-CON-02: Random-graph DSU components match networkx.connected_components identically."""
    dsu: DSU[int] = DSU()
    graph: nx.Graph[int] = nx.Graph()
    for i in range(n_nodes):
        dsu.find(i)
        graph.add_node(i)

    for u, v in edges:
        a, b = u % n_nodes, v % n_nodes
        dsu.union(a, b)
        graph.add_edge(a, b)

    dsu_comps = {frozenset(c) for c in dsu.components()}
    nx_comps = {frozenset(c) for c in nx.connected_components(graph)}
    assert dsu_comps == nx_comps
