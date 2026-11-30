"""GraphRAG pipeline: question -> graph retrieval -> Claude answer with citations."""

from __future__ import annotations

from dataclasses import dataclass

from .config import ConfigError, Settings
from .graph_store import KnowledgeGraph
from .llm import ClaudeClient, LLMAnswer
from .loaders import load_sources
from .prompts import SYSTEM_PROMPT, build_user_message
from .retriever import GraphRetriever, RetrievalResult


@dataclass
class GraphRAGResult:
    question: str
    retrieval: RetrievalResult
    answer: LLMAnswer | None

    @property
    def text(self) -> str:
        if self.answer is None:
            return "No disease, symptom or blood-sample entity in the question matched the graph."
        if self.answer.refused:
            return f"The model declined to answer (category: {self.answer.refusal_category})."
        return self.answer.text


def load_graph(settings: Settings):
    """Build the graph for the configured backend ("memory" or "neo4j")."""
    if settings.graph_backend == "memory":
        return load_sources(settings.graph_sources)
    if settings.graph_backend == "neo4j":
        from .neo4j_store import Neo4jGraph  # optional dependency

        return Neo4jGraph.from_settings(settings)
    raise ConfigError(f"GRAPH_BACKEND must be 'memory' or 'neo4j', got {settings.graph_backend!r}")


class GraphRAG:
    def __init__(
        self,
        settings: Settings,
        graph: KnowledgeGraph | None = None,
        llm: ClaudeClient | None = None,
    ) -> None:
        self.settings = settings
        self.graph = graph if graph is not None else load_graph(settings)
        self.retriever = GraphRetriever(self.graph, hops=settings.hops, max_edges=settings.max_edges)
        self._llm = llm

    @property
    def llm(self) -> ClaudeClient:
        # Created lazily so retrieval works before the .env is filled in.
        if self._llm is None:
            self._llm = ClaudeClient(self.settings)
        return self._llm

    def close(self) -> None:
        close = getattr(self.graph, "close", None)
        if close:
            close()

    def retrieve(self, question: str) -> RetrievalResult:
        return self.retriever.retrieve(question)

    def ask(self, question: str) -> GraphRAGResult:
        retrieval = self.retrieve(question)
        if retrieval.empty:
            # Nothing to ground on - don't spend a model call.
            return GraphRAGResult(question, retrieval, answer=None)
        answer = self.llm.answer(SYSTEM_PROMPT, build_user_message(question, retrieval.to_context()))
        return GraphRAGResult(question, retrieval, answer)
