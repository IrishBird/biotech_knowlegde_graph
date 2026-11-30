"""Settings loaded from the environment / .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    pass


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str
    effort: str
    fallbacks: str
    max_tokens: int
    graph_sources: str
    hops: int
    max_edges: int
    graph_backend: str = "memory"  # "memory" or "neo4j"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        # Real environment variables win over values in .env.
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        return cls(
            api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
            model=os.getenv("ANTHROPIC_MODEL", "").strip(),
            effort=os.getenv("ANTHROPIC_EFFORT", "").strip(),
            fallbacks=os.getenv("ANTHROPIC_FALLBACKS", "").strip(),
            max_tokens=_int("ANTHROPIC_MAX_TOKENS", 16000),
            graph_sources=os.getenv("GRAPH_SOURCES", "seed:data/seed_graph.json").strip(),
            hops=_int("RETRIEVAL_HOPS", 3),
            max_edges=_int("RETRIEVAL_MAX_EDGES", 150),
            graph_backend=os.getenv("GRAPH_BACKEND", "memory").strip().lower() or "memory",
            neo4j_uri=os.getenv("NEO4J_URI", "bolt://localhost:7687").strip(),
            neo4j_user=os.getenv("NEO4J_USER", "neo4j").strip(),
            neo4j_password=os.getenv("NEO4J_PASSWORD", "").strip(),
            neo4j_database=os.getenv("NEO4J_DATABASE", "neo4j").strip(),
        )

    def require_llm(self) -> None:
        """Raise a clear error if the Claude settings in .env are still empty."""
        missing = [
            name
            for name, value in (("ANTHROPIC_API_KEY", self.api_key), ("ANTHROPIC_MODEL", self.model))
            if not value
        ]
        if missing:
            raise ConfigError(
                f"Fill in {', '.join(missing)} in .env (see .env.example), "
                "or run with --retrieve-only to test the graph without Claude."
            )

    def require_neo4j(self) -> None:
        if not self.neo4j_password:
            raise ConfigError("Fill in NEO4J_PASSWORD in .env (see .env.example).")
