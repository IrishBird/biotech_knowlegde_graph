"""Graph retrieval: link entities in the question, then pull the connecting subgraph.

Steps
1. Entity linking - match n-grams of the question against node names/aliases
   (exact match first, then a fuzzy match for typos such as 'symptomp').
2. Path finding - all shortest paths between every pair of linked entities, so
   a question like "how is fatigue related to serum?" gets explicit chains such
   as Fatigue <- Hypothyroidism -> TSH -> Serum.
3. Neighbourhood expansion - breadth-first k-hop expansion around the linked
   entities, capped at `max_edges`.
4. Serialization - numbered triples ([E1], [E2], ...) the LLM must cite.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from itertools import combinations

from .graph_store import KnowledgeGraph, normalize
from .schema import Edge, Node, RelationType

MAX_NGRAM = 6
FUZZY_CUTOFF = 0.88
FUZZY_MAX_ALIASES = 50_000  # skip fuzzy matching on very large graphs (too slow)


@dataclass
class LinkedEntity:
    mention: str
    node: Node
    exact: bool


@dataclass
class RetrievalResult:
    question: str
    linked: list[LinkedEntity] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    paths: list[list[Edge]] = field(default_factory=list)
    graph: KnowledgeGraph | None = None

    @property
    def empty(self) -> bool:
        return not self.linked

    def to_context(self) -> str:
        """Render the subgraph as text for the LLM prompt."""
        assert self.graph is not None
        g = self.graph
        edge_ids = {e.key: f"E{i}" for i, e in enumerate(self.edges, start=1)}

        lines = ["## Linked entities"]
        for le in self.linked:
            how = "exact" if le.exact else "fuzzy"
            lines.append(
                f'- "{le.mention}" -> {le.node.type.value}: {le.node.name} [{le.node.id}] ({how} match)'
            )

        lines.append("\n## Triples")
        for e in self.edges:
            props = f" {e.props}" if e.props else ""
            lines.append(
                f"[{edge_ids[e.key]}] ({g.nodes[e.head].type.value}) {g.nodes[e.head].name} "
                f"--{e.relation.value}{props}--> "
                f"({g.nodes[e.tail].type.value}) {g.nodes[e.tail].name}  (source: {e.source})"
            )

        if self.paths:
            lines.append("\n## Paths between linked entities")
            for path in self.paths:
                lines.append(" -> ".join(edge_ids[e.key] for e in path))
        return "\n".join(lines)


class GraphRetriever:
    def __init__(
        self,
        graph: KnowledgeGraph,
        hops: int = 3,
        max_edges: int = 150,
        relations: set[RelationType] | None = None,
    ) -> None:
        self.graph = graph
        self.hops = hops
        self.max_edges = max_edges
        self.relations = relations

    # ------------------------------------------------------------ linking
    def link_entities(self, question: str) -> list[LinkedEntity]:
        tokens = normalize(question).split()
        taken = [False] * len(tokens)
        linked: dict[str, LinkedEntity] = {}

        allow_fuzzy = self.graph.alias_count() <= FUZZY_MAX_ALIASES
        alias_keys = list(self.graph.alias_keys()) if allow_fuzzy else []

        def match(phrase: str, fuzzy: bool) -> set[str]:
            if not fuzzy:
                return self.graph.lookup(phrase)
            if not allow_fuzzy or len(phrase) < 5:
                return set()
            close = difflib.get_close_matches(phrase, alias_keys, n=1, cutoff=FUZZY_CUTOFF)
            return self.graph.lookup(close[0]) if close else set()

        # Pass 1: exact matches everywhere; pass 2: fuzzy (typos) on leftover tokens only,
        # so "to whole blood" can't fuzzy-match before the exact "whole blood" is found.
        # Within a pass, longest n-grams first so "type 2 diabetes" beats "diabetes".
        for fuzzy, max_size in ((False, MAX_NGRAM), (True, 3)):
            for size in range(min(max_size, len(tokens)), 0, -1):
                for start in range(len(tokens) - size + 1):
                    if any(taken[start : start + size]):
                        continue
                    phrase = " ".join(tokens[start : start + size])
                    ids = match(phrase, fuzzy)
                    if not ids:
                        continue
                    for i in range(start, start + size):
                        taken[i] = True
                    for node_id in sorted(ids):
                        linked.setdefault(
                            node_id, LinkedEntity(phrase, self.graph.nodes[node_id], not fuzzy)
                        )
        return list(linked.values())

    # ------------------------------------------------------------ retrieval
    def retrieve(self, question: str) -> RetrievalResult:
        result = RetrievalResult(question=question, graph=self.graph)
        result.linked = self.link_entities(question)
        if result.empty:
            return result

        selected: dict[tuple[str, str, str], Edge] = {}

        # 1. explicit paths between linked entities (always kept)
        seed_ids = [le.node.id for le in result.linked]
        for a, b in combinations(seed_ids, 2):
            for path in self.graph.shortest_paths(a, b, max_hops=self.hops + 1):
                result.paths.append(path)
                for e in path:
                    selected[e.key] = e

        # 2. k-hop neighbourhood, breadth first, until the edge budget is used
        visited = set(seed_ids)
        frontier = sorted(seed_ids)
        for _ in range(self.hops):
            next_frontier: list[str] = []
            for node_id in frontier:
                for e in sorted(
                    self.graph.incident_edges(node_id, self.relations), key=lambda e: e.key
                ):
                    if len(selected) >= self.max_edges:
                        break
                    selected.setdefault(e.key, e)
                    other = e.tail if e.head == node_id else e.head
                    if other not in visited:
                        visited.add(other)
                        next_frontier.append(other)
            frontier = next_frontier
            if not frontier or len(selected) >= self.max_edges:
                break

        result.edges = list(selected.values())
        return result
