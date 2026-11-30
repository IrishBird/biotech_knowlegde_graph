"""Neo4j-backed knowledge graph with the same read interface as KnowledgeGraph.

Data model in Neo4j
    (:Entity:<NodeType> {id, name, aliases, xrefs_json, props_json})
    (:Alias {key})-[:ALIAS_OF]->(:Entity)          normalized name/alias index
    (:Entity)-[:HAS_SYMPTOM|HAS_BIOMARKER|MEASURED_IN|ASSOCIATED_GENE {source, props_json}]->(:Entity)

Nested dicts (xrefs, props) are stored as JSON strings because Neo4j
properties cannot hold maps.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from neo4j import Driver, GraphDatabase

from .config import Settings
from .graph_store import KnowledgeGraph, normalize
from .schema import Edge, Node, NodeType, RelationType

REL_TYPES = [r.value for r in RelationType]
_REL_PATTERN = "|".join(REL_TYPES)
BATCH = 5_000

_SCHEMA = [
    "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT alias_key IF NOT EXISTS FOR (a:Alias) REQUIRE a.key IS UNIQUE",
]


def _node_from_record(props: Mapping[str, Any]) -> Node:
    return Node(
        id=props["id"],
        type=NodeType(props["type"]),
        name=props["name"],
        aliases=list(props.get("aliases") or []),
        xrefs=json.loads(props.get("xrefs_json") or "{}"),
        props=json.loads(props.get("props_json") or "{}"),
    )


class _NodeView(Mapping[str, Node]):
    """Dict-like `graph.nodes[...]` that fetches from Neo4j and caches."""

    def __init__(self, store: "Neo4jGraph") -> None:
        self._store = store
        self._cache: dict[str, Node] = {}

    def __getitem__(self, node_id: str) -> Node:
        if node_id not in self._cache:
            records = self._store._run(
                "MATCH (n:Entity {id: $id}) RETURN properties(n) AS n", id=node_id
            )
            if not records:
                raise KeyError(node_id)
            self._cache[node_id] = _node_from_record(records[0]["n"])
        return self._cache[node_id]

    def put(self, props: Mapping[str, Any]) -> None:
        if props["id"] not in self._cache:
            self._cache[props["id"]] = _node_from_record(props)

    def __iter__(self) -> Iterator[str]:
        return (r["id"] for r in self._store._run("MATCH (n:Entity) RETURN n.id AS id"))

    def __len__(self) -> int:
        return self._store._run("MATCH (n:Entity) RETURN count(n) AS c")[0]["c"]


class Neo4jGraph:
    def __init__(self, driver: Driver, database: str = "neo4j") -> None:
        self.driver = driver
        self.database = database
        self.nodes = _NodeView(self)
        self._alias_keys: list[str] | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "Neo4jGraph":
        settings.require_neo4j()
        driver = GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )
        driver.verify_connectivity()
        return cls(driver, settings.neo4j_database)

    def close(self) -> None:
        self.driver.close()

    def _run(self, query: str, **params: Any) -> list:
        records, _, _ = self.driver.execute_query(query, params, database_=self.database)
        return records

    # ------------------------------------------------------------ read API
    def lookup(self, label: str) -> set[str]:
        records = self._run(
            "MATCH (:Alias {key: $key})-[:ALIAS_OF]->(n:Entity) RETURN n.id AS id",
            key=normalize(label),
        )
        return {r["id"] for r in records}

    def alias_count(self) -> int:
        return self._run("MATCH (a:Alias) RETURN count(a) AS c")[0]["c"]

    def alias_keys(self) -> list[str]:
        if self._alias_keys is None:
            self._alias_keys = [r["k"] for r in self._run("MATCH (a:Alias) RETURN a.key AS k")]
        return self._alias_keys

    def _edges_from(self, rels: list) -> list[Edge]:
        edges = []
        for rel in rels:
            self.nodes.put(dict(rel.start_node))
            self.nodes.put(dict(rel.end_node))
            edges.append(
                Edge(
                    head=rel.start_node["id"],
                    relation=RelationType(rel.type),
                    tail=rel.end_node["id"],
                    props=json.loads(rel.get("props_json") or "{}"),
                    source=rel.get("source") or "unknown",
                )
            )
        return edges

    def incident_edges(
        self, node_id: str, relations: set[RelationType] | None = None
    ) -> list[Edge]:
        types = [r.value for r in relations] if relations else REL_TYPES
        records = self._run(
            "MATCH (:Entity {id: $id})-[r]-(:Entity) WHERE type(r) IN $types RETURN r",
            id=node_id,
            types=types,
        )
        return self._edges_from([r["r"] for r in records])

    def shortest_paths(
        self, start: str, goal: str, max_hops: int = 4, limit: int = 10
    ) -> list[list[Edge]]:
        if start == goal:
            return []
        # Variable-length bounds cannot be query parameters; max_hops is an int we control.
        query = (
            "MATCH (a:Entity {id: $a}), (b:Entity {id: $b}) "
            f"MATCH p = allShortestPaths((a)-[:{_REL_PATTERN}*..{int(max_hops)}]-(b)) "
            "RETURN relationships(p) AS rels LIMIT $limit"
        )
        records = self._run(query, a=start, b=goal, limit=limit)
        return [self._edges_from(r["rels"]) for r in records]

    def stats(self) -> dict[str, int]:
        counts = {
            r["t"]: r["c"]
            for r in self._run("MATCH (n:Entity) RETURN n.type AS t, count(n) AS c")
        }
        counts["edges"] = self._run(
            f"MATCH ()-[r:{_REL_PATTERN}]->() RETURN count(r) AS c"
        )[0]["c"]
        return counts

    # ------------------------------------------------------------ write API
    def import_graph(self, graph: KnowledgeGraph) -> dict[str, int]:
        """Idempotently copy an in-memory graph into Neo4j (MERGE on ids)."""
        for statement in _SCHEMA:
            self._run(statement)

        nodes = [
            {
                "id": n.id,
                "type": n.type.value,
                "name": n.name,
                "aliases": n.aliases,
                "xrefs_json": json.dumps(n.xrefs, sort_keys=True),
                "props_json": json.dumps(n.props, sort_keys=True),
                "keys": sorted({k for k in (normalize(x) for x in n.labels()) if k}),
            }
            for n in graph.nodes.values()
        ]
        by_type: dict[str, list[dict]] = {}
        for row in nodes:
            by_type.setdefault(row["type"], []).append(row)
        for node_type, rows in by_type.items():
            label = NodeType(node_type).value  # validated enum value, safe to interpolate
            for i in range(0, len(rows), BATCH):
                self._run(
                    f"""
                    UNWIND $rows AS row
                    MERGE (n:Entity {{id: row.id}})
                    SET n:{label}, n.type = row.type, n.name = row.name,
                        n.aliases = row.aliases, n.xrefs_json = row.xrefs_json,
                        n.props_json = row.props_json
                    WITH n, row
                    UNWIND row.keys AS key
                    MERGE (a:Alias {{key: key}})
                    MERGE (a)-[:ALIAS_OF]->(n)
                    """,
                    rows=rows[i : i + BATCH],
                )

        by_rel: dict[str, list[dict]] = {}
        for e in graph.edges:
            by_rel.setdefault(e.relation.value, []).append(
                {
                    "head": e.head,
                    "tail": e.tail,
                    "source": e.source,
                    "props_json": json.dumps(e.props, sort_keys=True),
                }
            )
        for rel, rows in by_rel.items():
            rel_type = RelationType(rel).value  # validated enum value
            for i in range(0, len(rows), BATCH):
                self._run(
                    f"""
                    UNWIND $rows AS row
                    MATCH (h:Entity {{id: row.head}}), (t:Entity {{id: row.tail}})
                    MERGE (h)-[r:{rel_type}]->(t)
                    SET r.source = row.source, r.props_json = row.props_json
                    """,
                    rows=rows[i : i + BATCH],
                )
        self._alias_keys = None
        return self.stats()
