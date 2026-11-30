"""Loaders that populate a KnowledgeGraph from curated or open-source data."""

from __future__ import annotations

from pathlib import Path

from ..config import PROJECT_ROOT
from ..graph_store import KnowledgeGraph
from .primekg import load_primekg
from .seed import load_seed

LOADERS = {
    "seed": load_seed,
    "primekg": load_primekg,
}


def load_sources(spec: str, graph: KnowledgeGraph | None = None) -> KnowledgeGraph:
    """Load a comma-separated source spec such as 'seed:data/seed_graph.json,primekg:data/raw/kg.csv'."""
    graph = graph or KnowledgeGraph()
    for item in filter(None, (s.strip() for s in spec.split(","))):
        kind, sep, path = item.partition(":")
        if not sep or kind not in LOADERS:
            raise ValueError(
                f"Bad graph source {item!r}; expected one of {sorted(LOADERS)} as '<kind>:<path>'"
            )
        file = Path(path)
        if not file.is_absolute() and not file.exists():
            file = PROJECT_ROOT / file  # relative paths resolve from the repo root
        LOADERS[kind](graph, file)
    return graph
