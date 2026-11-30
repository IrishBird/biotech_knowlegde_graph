"""Command line entry point.

    python -m graphrag "Which blood sample is used to test for type 2 diabetes?"
    python -m graphrag --retrieve-only "how is fatigue related to serum"
    python -m graphrag --stats
    python -m graphrag --import-neo4j     # copy GRAPH_SOURCES into Neo4j
"""

from __future__ import annotations

import argparse
import sys

import anthropic
from neo4j.exceptions import AuthError as Neo4jAuthError
from neo4j.exceptions import ServiceUnavailable

from .config import ConfigError, Settings
from .pipeline import GraphRAG


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="graphrag",
        description="GraphRAG over a disease / symptom / blood-sample knowledge graph.",
    )
    parser.add_argument("question", nargs="?", help="natural-language question")
    parser.add_argument(
        "--retrieve-only",
        action="store_true",
        help="print the retrieved subgraph without calling Claude (no API key needed)",
    )
    parser.add_argument("--stats", action="store_true", help="print graph size and exit")
    parser.add_argument(
        "--import-neo4j",
        action="store_true",
        help="load GRAPH_SOURCES and write them into the Neo4j server from .env",
    )
    parser.add_argument("--show-context", action="store_true", help="also print the graph context")
    args = parser.parse_args(argv)

    settings = Settings.from_env()

    if args.import_neo4j:
        return _import_neo4j(settings)

    try:
        rag = GraphRAG(settings)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except ServiceUnavailable:
        print(f"Cannot reach Neo4j at {settings.neo4j_uri} - is it running?", file=sys.stderr)
        return 2
    except Neo4jAuthError:
        print("Neo4j rejected NEO4J_USER / NEO4J_PASSWORD from .env.", file=sys.stderr)
        return 2
    try:
        return _run(rag, settings, args, parser)
    finally:
        rag.close()


def _import_neo4j(settings: Settings) -> int:
    from .loaders import load_sources
    from .neo4j_store import Neo4jGraph

    try:
        store = Neo4jGraph.from_settings(settings)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except ServiceUnavailable:
        print(f"Cannot reach Neo4j at {settings.neo4j_uri} - is it running?", file=sys.stderr)
        return 2
    except Neo4jAuthError:
        print("Neo4j rejected NEO4J_USER / NEO4J_PASSWORD from .env.", file=sys.stderr)
        return 2
    try:
        graph = load_sources(settings.graph_sources)
        print(f"Importing {settings.graph_sources} into {settings.neo4j_uri} ...")
        for key, value in sorted(store.import_graph(graph).items()):
            print(f"{key:12} {value}")
    finally:
        store.close()
    return 0


def _run(rag: GraphRAG, settings: Settings, args, parser) -> int:
    if args.stats:
        for key, value in sorted(rag.graph.stats().items()):
            print(f"{key:12} {value}")
        return 0
    if not args.question:
        parser.error("a question is required (or use --stats)")

    if args.retrieve_only:
        retrieval = rag.retrieve(args.question)
        print(retrieval.to_context() if not retrieval.empty else "No entities matched the graph.")
        return 0

    try:
        result = rag.ask(args.question)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except anthropic.AuthenticationError:
        print("ANTHROPIC_API_KEY in .env was rejected.", file=sys.stderr)
        return 2
    except anthropic.NotFoundError:
        print(f"Model {settings.model!r} was not found - check ANTHROPIC_MODEL.", file=sys.stderr)
        return 2
    except anthropic.RateLimitError:
        print("Rate limited by the API - retry shortly.", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as exc:
        print(f"API error {exc.status_code}: {exc.message}", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("Could not reach the Anthropic API - check the network.", file=sys.stderr)
        return 1

    if args.show_context and not result.retrieval.empty:
        print(result.retrieval.to_context(), end="\n\n---\n\n")
    print(result.text)
    if result.answer is not None:
        if result.answer.truncated:
            print("\n[warning] answer hit ANTHROPIC_MAX_TOKENS and was cut off", file=sys.stderr)
        print(f"\n(model: {result.answer.model})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
