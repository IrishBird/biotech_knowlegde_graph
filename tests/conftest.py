import pytest

from graphrag.config import PROJECT_ROOT, Settings
from graphrag.loaders import load_sources


@pytest.fixture
def graph():
    return load_sources(f"seed:{PROJECT_ROOT / 'data' / 'seed_graph.json'}")


@pytest.fixture
def settings():
    return Settings(
        api_key="test-key",
        model="claude-opus-5-5",
        effort="high",
        fallbacks="default",
        max_tokens=1000,
        graph_sources="seed:data/seed_graph.json",
        hops=3,
        max_edges=150,
    )
