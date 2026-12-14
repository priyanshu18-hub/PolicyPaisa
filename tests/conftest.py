import pytest

@pytest.fixture(scope="session")
def _embed_cache_root(tmp_path_factory):
    return tmp_path_factory.mktemp("embedcache")

@pytest.fixture(autouse=True)
def _isolate_embedding_cache(monkeypatch, _embed_cache_root):
    """Keep the on-disk embedding cache out of the project folder while testing."""
    monkeypatch.setenv("EMBED_CACHE_DIR", str(_embed_cache_root))
