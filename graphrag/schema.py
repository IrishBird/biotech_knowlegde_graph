"""Graph schema: node types, relation types and the Node / Edge records.

The core question this graph answers is how a disease, its symptoms and the
blood samples used to test for it are connected:

    Symptom <-HAS_SYMPTOM- Disease -HAS_BIOMARKER-> Biomarker -MEASURED_IN-> BloodSample

Gene nodes are optional and come from large open-source graphs such as PrimeKG.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class NodeType(str, Enum):
    DISEASE = "Disease"
    SYMPTOM = "Symptom"
    BIOMARKER = "Biomarker"  # a blood test / analyte, e.g. HbA1c, ferritin
    BLOOD_SAMPLE = "BloodSample"  # a specimen type, e.g. serum, EDTA whole blood
    GENE = "Gene"


class RelationType(str, Enum):
    HAS_SYMPTOM = "HAS_SYMPTOM"  # Disease -> Symptom
    HAS_BIOMARKER = "HAS_BIOMARKER"  # Disease -> Biomarker  (props: direction)
    MEASURED_IN = "MEASURED_IN"  # Biomarker -> BloodSample
    ASSOCIATED_GENE = "ASSOCIATED_GENE"  # Disease -> Gene


# Which (head type, tail type) pairs each relation may connect.
RELATION_SIGNATURES: dict[RelationType, tuple[NodeType, NodeType]] = {
    RelationType.HAS_SYMPTOM: (NodeType.DISEASE, NodeType.SYMPTOM),
    RelationType.HAS_BIOMARKER: (NodeType.DISEASE, NodeType.BIOMARKER),
    RelationType.MEASURED_IN: (NodeType.BIOMARKER, NodeType.BLOOD_SAMPLE),
    RelationType.ASSOCIATED_GENE: (NodeType.DISEASE, NodeType.GENE),
}


@dataclass
class Node:
    id: str
    type: NodeType
    name: str
    aliases: list[str] = field(default_factory=list)
    # Cross-references to ontologies, e.g. {"MONDO": "...", "HPO": "...", "LOINC": "..."}
    xrefs: dict[str, str] = field(default_factory=dict)
    props: dict[str, Any] = field(default_factory=dict)

    def labels(self) -> list[str]:
        return [self.name, *self.aliases]


@dataclass
class Edge:
    head: str
    relation: RelationType
    tail: str
    props: dict[str, Any] = field(default_factory=dict)
    source: str = "unknown"  # provenance, e.g. "seed", "PrimeKG"

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.head, self.relation.value, self.tail)
