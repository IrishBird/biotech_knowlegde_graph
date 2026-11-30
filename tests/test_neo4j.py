"""Integration test: the Neo4j backend must retrieve the same evidence as the in-memory one.

Runs only when the Neo4j server from .env is reachable (docker compose up -d);
otherwise it is skipped. It MERGEs the seed graph into that database.
"""

import pytest

from graphrag.config import Settings
from graphrag.retriever import GraphRetriever

QUESTIONS = [
    "How is fatigue related to a serum sample?",
    "Which blood sample is used to test type 2 diabetes?",
    "fever and confusion, which tubes?",
    "blood sample for hypothyroidsm",  # fuzzy match
]


@pytest.fixture(scope="module")
def neo4j_graph():
    neo4j_store = pytest.importorskip("graphrag.neo4j_store")
    settings = Settings.from_env()
    if not settings.neo4j_password:
        pytest.skip("NEO4J_PASSWORD not set")
    try:
        store = neo4j_store.Neo4jGraph.from_settings(settings)
    except Exception as exc:  # server not running
        pytest.skip(f"Neo4j not reachable: {exc}")
    yield store
    store.close()


def _summary(result):
    return (
        [le.node.id for le in result.linked],
        {e.key for e in result.edges},
        sorted(tuple(e.key for e in p) for p in result.paths),
    )


def test_import_and_parity_with_memory(graph, neo4j_graph):
    stats = neo4j_graph.import_graph(graph)
    for key, value in graph.stats().items():
        assert stats[key] >= value

    for q in QUESTIONS:
        mem = GraphRetriever(graph).retrieve(q)
        neo = GraphRetriever(neo4j_graph).retrieve(q)
        mem_linked, mem_edges, mem_paths = _summary(mem)
        neo_linked, neo_edges, neo_paths = _summary(neo)
        assert neo_linked == mem_linked, q
        assert neo_paths == mem_paths, q
        assert neo_edges == mem_edges, q
