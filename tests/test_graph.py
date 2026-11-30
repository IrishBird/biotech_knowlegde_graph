from pathlib import Path

import pytest

from graphrag.graph_store import KnowledgeGraph
from graphrag.loaders.primekg import load_primekg
from graphrag.schema import Edge, Node, NodeType, RelationType


def test_seed_loads_all_node_types(graph):
    stats = graph.stats()
    for t in ("Disease", "Symptom", "Biomarker", "BloodSample"):
        assert stats[t] > 0


def test_alias_lookup_is_normalized(graph):
    assert graph.lookup("Type-2 Diabetes") == {"dis:t2d"}
    assert graph.lookup("HEMOGLOBIN A1C") == {"bm:hba1c"}


def test_relation_signature_is_enforced():
    g = KnowledgeGraph()
    g.add_node(Node("s", NodeType.SYMPTOM, "Fever"))
    g.add_node(Node("b", NodeType.BLOOD_SAMPLE, "Serum"))
    with pytest.raises(ValueError):
        g.add_edge(Edge("s", RelationType.MEASURED_IN, "b"))


def test_shortest_paths_return_every_disease_chain(graph):
    paths = graph.shortest_paths("sym:fatigue", "sample:serum")
    via = {graph.nodes[p[0].head].name for p in paths}
    # Fatigue <- disease -> serum biomarker -> Serum, for each matching disease
    assert {"Hypothyroidism", "Chronic kidney disease", "Rheumatoid arthritis"} <= via
    assert all(len(p) == 3 for p in paths)


def test_primekg_loader_keeps_mapped_disease_first_rows():
    g = KnowledgeGraph()
    load_primekg(g, Path(__file__).parent / "fixtures" / "primekg_sample.csv")
    assert g.stats() == {"Disease": 1, "Symptom": 1, "Gene": 1, "edges": 2}
    assert g.lookup("fatigue")
