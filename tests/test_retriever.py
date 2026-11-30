from graphrag.retriever import GraphRetriever


def test_links_longest_phrase_first(graph):
    linked = GraphRetriever(graph).link_entities("Does type 2 diabetes need fasting glucose?")
    assert [le.node.id for le in linked] == ["dis:t2d", "bm:fasting_glucose"]


def test_fuzzy_linking_handles_typos(graph):
    linked = GraphRetriever(graph).link_entities("blood sample for hypothyroidsm")
    assert any(le.node.id == "dis:hypothyroidism" and not le.exact for le in linked)


def test_exact_match_wins_over_fuzzy_superstring(graph):
    linked = GraphRetriever(graph).link_entities("How is polyuria related to whole blood?")
    by_id = {le.node.id: le for le in linked}
    assert by_id["sample:whole_blood_edta"].mention == "whole blood"
    assert all(le.exact for le in linked)


def test_retrieval_contains_disease_symptom_sample_chain(graph):
    result = GraphRetriever(graph).retrieve("How is polyuria related to whole blood?")
    context = result.to_context()
    assert result.paths, "expected a path between the symptom and the sample"
    assert "Polyuria" in context and "HbA1c" in context and "Whole blood (EDTA)" in context


def test_edge_budget_is_respected(graph):
    result = GraphRetriever(graph, hops=3, max_edges=5).retrieve("fatigue")
    assert len(result.edges) <= 5


def test_no_entities_gives_empty_result(graph):
    assert GraphRetriever(graph).retrieve("what is the weather today").empty
