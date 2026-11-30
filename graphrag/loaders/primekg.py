"""Load disease-phenotype and disease-gene edges from PrimeKG's kg.csv.

PrimeKG (Chandak, Huang & Zitnik, Scientific Data 2023) is distributed via
Harvard Dataverse. Download kg.csv into data/raw/ and add
`primekg:data/raw/kg.csv` to GRAPH_SOURCES.

PrimeKG has no blood-specimen nodes, so it contributes Disease, Symptom
(PrimeKG 'effect/phenotype', mostly HPO terms) and Gene nodes. Link them to
blood tests by merging with the seed graph or a LOINC-based loader.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..graph_store import KnowledgeGraph
from ..schema import Edge, Node, NodeType, RelationType

# PrimeKG relation -> (our relation, expected x_type, expected y_type)
_RELATIONS = {
    "disease_phenotype_positive": (RelationType.HAS_SYMPTOM, "disease", "effect/phenotype"),
    "disease_protein": (RelationType.ASSOCIATED_GENE, "disease", "gene/protein"),
}

_TYPES = {
    "disease": NodeType.DISEASE,
    "effect/phenotype": NodeType.SYMPTOM,
    "gene/protein": NodeType.GENE,
}


def _node(row: dict[str, str], side: str) -> Node:
    kind = row[f"{side}_type"]
    source = row[f"{side}_source"]
    ident = row[f"{side}_id"]
    return Node(
        id=f"primekg:{kind}:{source}:{ident}",
        type=_TYPES[kind],
        name=row[f"{side}_name"],
        xrefs={source: ident},
    )


def load_primekg(graph: KnowledgeGraph, path: Path) -> KnowledgeGraph:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            mapping = _RELATIONS.get(row["relation"])
            if mapping is None:
                continue
            relation, head_kind, tail_kind = mapping
            # PrimeKG stores both directions of some relations; keep the disease-first one.
            if row["x_type"] != head_kind or row["y_type"] != tail_kind:
                continue
            head = graph.add_node(_node(row, "x"))
            tail = graph.add_node(_node(row, "y"))
            graph.add_edge(Edge(head=head.id, relation=relation, tail=tail.id, source="PrimeKG"))
    return graph
