"""In-memory knowledge graph with an alias index for entity linking.

This is deliberately dependency-free so the framework runs anywhere. For
graphs with millions of edges, implement the same public methods on top of a
graph database (e.g. Neo4j) and the retriever keeps working unchanged.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Iterable

from .schema import RELATION_SIGNATURES, Edge, Node, NodeType, RelationType

_NON_WORD = re.compile(r"[^a-z0-9]+")


def normalize(text: str) -> str:
    """Lowercase and collapse punctuation/whitespace so 'Type-2 Diabetes' == 'type 2 diabetes'."""
    return _NON_WORD.sub(" ", text.lower()).strip()


class KnowledgeGraph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self._edges: dict[tuple[str, str, str], Edge] = {}
        self._out: dict[str, list[Edge]] = defaultdict(list)
        self._in: dict[str, list[Edge]] = defaultdict(list)
        self._alias_index: dict[str, set[str]] = defaultdict(set)

    # ------------------------------------------------------------------ build
    def add_node(self, node: Node) -> Node:
        """Add a node; if the id exists, merge aliases/xrefs/props into it."""
        existing = self.nodes.get(node.id)
        if existing is None:
            self.nodes[node.id] = node
            existing = node
        else:
            for alias in node.labels():
                if alias != existing.name and alias not in existing.aliases:
                    existing.aliases.append(alias)
            existing.xrefs.update(node.xrefs)
            existing.props.update(node.props)
        for label in existing.labels():
            key = normalize(label)
            if key:
                self._alias_index[key].add(existing.id)
        return existing

    def add_edge(self, edge: Edge) -> None:
        for end in (edge.head, edge.tail):
            if end not in self.nodes:
                raise KeyError(f"Edge {edge.key} references unknown node {end!r}")
        head_type, tail_type = RELATION_SIGNATURES[edge.relation]
        actual = (self.nodes[edge.head].type, self.nodes[edge.tail].type)
        if actual != (head_type, tail_type):
            raise ValueError(
                f"{edge.relation.value} must connect {head_type.value}->{tail_type.value}, "
                f"got {actual[0].value}->{actual[1].value}"
            )
        if edge.key in self._edges:
            self._edges[edge.key].props.update(edge.props)
            return
        self._edges[edge.key] = edge
        self._out[edge.head].append(edge)
        self._in[edge.tail].append(edge)

    # ------------------------------------------------------------------ query
    @property
    def edges(self) -> list[Edge]:
        return list(self._edges.values())

    def lookup(self, label: str) -> set[str]:
        """Node ids whose name or alias normalizes to `label`."""
        return set(self._alias_index.get(normalize(label), set()))

    def alias_keys(self) -> Iterable[str]:
        return self._alias_index.keys()

    def alias_count(self) -> int:
        return len(self._alias_index)

    def incident_edges(
        self, node_id: str, relations: set[RelationType] | None = None
    ) -> list[Edge]:
        """Edges touching `node_id` in either direction, optionally filtered by relation."""
        edges = self._out.get(node_id, []) + self._in.get(node_id, [])
        if relations:
            edges = [e for e in edges if e.relation in relations]
        return edges

    def nodes_of_type(self, node_type: NodeType) -> list[Node]:
        return [n for n in self.nodes.values() if n.type == node_type]

    def shortest_paths(
        self, start: str, goal: str, max_hops: int = 4, limit: int = 10
    ) -> list[list[Edge]]:
        """All shortest undirected paths (as edge lists) from start to goal, up to `limit`."""
        if start == goal:
            return []
        depth = {start: 0}
        parents: dict[str, list[tuple[str, Edge]]] = defaultdict(list)
        frontier = deque([start])
        while frontier:
            current = frontier.popleft()
            if depth[current] >= max_hops or (goal in depth and depth[current] >= depth[goal]):
                continue
            for edge in sorted(self.incident_edges(current), key=lambda e: e.key):
                nxt = edge.tail if edge.head == current else edge.head
                if nxt not in depth:
                    depth[nxt] = depth[current] + 1
                    frontier.append(nxt)
                if depth[nxt] == depth[current] + 1:
                    parents[nxt].append((current, edge))
        if goal not in depth:
            return []

        paths: list[list[Edge]] = []

        def walk(node: str, suffix: list[Edge]) -> None:
            if len(paths) >= limit:
                return
            if node == start:
                paths.append(list(reversed(suffix)))
                return
            for prev, edge in parents[node]:
                walk(prev, suffix + [edge])

        walk(goal, [])
        return paths

    def stats(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for node in self.nodes.values():
            counts[node.type.value] += 1
        counts["edges"] = len(self._edges)
        return dict(counts)
