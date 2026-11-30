"""Load the curated JSON seed graph (see data/seed_graph.json for the format)."""

from __future__ import annotations

import json
from pathlib import Path

from ..graph_store import KnowledgeGraph
from ..schema import Edge, Node, NodeType, RelationType


def load_seed(graph: KnowledgeGraph, path: Path) -> KnowledgeGraph:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    source = data.get("source", "seed")
    for raw in data["nodes"]:
        graph.add_node(
            Node(
                id=raw["id"],
                type=NodeType(raw["type"]),
                name=raw["name"],
                aliases=list(raw.get("aliases", [])),
                xrefs=dict(raw.get("xrefs", {})),
                props=dict(raw.get("props", {})),
            )
        )
    for raw in data["edges"]:
        graph.add_edge(
            Edge(
                head=raw["head"],
                relation=RelationType(raw["relation"]),
                tail=raw["tail"],
                props=dict(raw.get("props", {})),
                source=raw.get("source", source),
            )
        )
    return graph
