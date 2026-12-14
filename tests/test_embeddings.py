"""Embedding upgrade tests.

* Tests marked "stub" run the real SBertEmbedder code with a FAKE `sentence_transformers` module (deterministic 384-d
  bag-of-words vectors). They prove configuration, loading, reuse, errors and index handling; they say NOTHING about
  semantic quality.
* TestRealSentenceTransformers uses the actual all-MiniLM-L6-v2 model. It is SKIPPED (with a reason) when the package
  or the model is not available, and only a run where it is not skipped counts as a real semantic test.
"""
import logging, sys, types
sys.path.insert(0, ".")
import numpy as np
import pytest
from policypaisa import config, embeddings as E
from policypaisa.embeddings import HashEmbedder, SBertEmbedder, EmbedderUnavailableError, get_embedder, embed_documents
from policypaisa.pipeline import Assistant, Session, Index
from policypaisa.retrieval import VectorStore, BM25
from policypaisa.cache import GuardedCache
from policypaisa.policy_data import clauses


# ------------------------------------------------------------------ stub sentence_transformers
class FakeST:
    loads = 0
    encode_calls = 0
    texts_encoded = 0
    def __init__(self, name, device=None):
        FakeST.loads += 1; self.name, self.device = name, device
    def get_sentence_embedding_dimension(self):
        return 384
    def encode(self, texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False):
        assert isinstance(texts, list)            # the embedder must hand over batches, not single strings
        FakeST.encode_calls += 1; FakeST.texts_encoded += len(texts)
        out = np.zeros((len(texts), 384), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in t.lower().split():
                out[i, E._h("w:" + w) % 384] += 1.0
        n = np.linalg.norm(out, axis=1, keepdims=True); n[n == 0] = 1
        return out / n if normalize_embeddings else out


@pytest.fixture
def fake_st(monkeypatch):
    """Install the fake package and isolate the shared model / embedder caches for the duration of the test."""
    mod = types.ModuleType("sentence_transformers"); mod.SentenceTransformer = FakeST
    monkeypatch.setitem(sys.modules, "sentence_transformers", mod)
    saved = (dict(E._MODELS), dict(E._INSTANCES)); E._MODELS.clear(); E._INSTANCES.clear()
    FakeST.loads = FakeST.encode_calls = FakeST.texts_encoded = 0
    monkeypatch.delenv("EMBEDDER", raising=False)
    yield FakeST
    E._MODELS.clear(); E._MODELS.update(saved[0]); E._INSTANCES.clear(); E._INSTANCES.update(saved[1])


@pytest.fixture
def isolated(monkeypatch):
    """Isolate the shared caches without installing a fake package."""
    saved = (dict(E._MODELS), dict(E._INSTANCES)); E._MODELS.clear(); E._INSTANCES.clear()
    monkeypatch.delenv("EMBEDDER", raising=False)
    yield
    E._MODELS.clear(); E._MODELS.update(saved[0]); E._INSTANCES.clear(); E._INSTANCES.update(saved[1])


# ------------------------------------------------------------------ 1/2. configuration
def test_sbert_configuration_stub(fake_st, monkeypatch):
    monkeypatch.setenv("EMBEDDER", "sbert")
    e = get_embedder()
    assert isinstance(e, SBertEmbedder) and e.model_id == "sbert:sentence-transformers/all-MiniLM-L6-v2"
    assert e.requested == "sbert" and e.fallback_reason is None and e.device == "cpu"

def test_hash_configuration(isolated, monkeypatch):
    monkeypatch.setenv("EMBEDDER", "hash")
    e = get_embedder()
    assert isinstance(e, HashEmbedder) and e.model_id == "hash-512" and e.requested == "hash" and e.fallback_reason is None

def test_default_prefers_sbert_when_available_stub(fake_st):
    e = get_embedder()
    assert isinstance(e, SBertEmbedder) and e.requested == "auto" and e.fallback_reason is None

def test_unknown_embedder_value_is_rejected(isolated, monkeypatch):
    monkeypatch.setenv("EMBEDDER", "openai")
    with pytest.raises(ValueError):
        get_embedder()


# ------------------------------------------------------------------ 3/4/5. dimensions and normalisation
@pytest.mark.parametrize("kind,dim", [("hash", 512), ("sbert", 384)])
def test_dimensions_and_query_document_consistency(fake_st, kind, dim):
    e = get_embedder(kind)
    assert e.dim == dim
    idx = Index("v2", e)
    assert idx.store.vecs.shape == (len(clauses("v2")), dim) and idx.store.dim == dim
    q = e.embed("What is the meal limit for Grade A?")
    assert q.shape == (dim,) and q.dtype == np.float32
    assert idx.store.search(q, 3)                                   # query and documents share a dimension

@pytest.mark.parametrize("kind", ["hash", "sbert"])
def test_vectors_are_unit_norm_and_batch_matches_single(fake_st, kind):
    e = get_embedder(kind); texts = ["meal limit grade A", "cab receipt required", "alcohol is not reimbursable"]
    batch = e.embed_batch(texts)
    assert np.allclose(np.linalg.norm(batch, axis=1), 1.0, atol=1e-5)
    assert np.allclose(batch, np.vstack([e.embed(t) for t in texts]), atol=1e-5)
    assert float(e.embed("x") @ e.embed("x")) == pytest.approx(1.0, abs=1e-5)       # dot product == cosine

def test_batch_calls_encode_once_stub(fake_st):
    e = get_embedder("sbert"); e.embed_batch([f"text {i}" for i in range(40)])
    assert fake_st.encode_calls == 1 and fake_st.texts_encoded == 40                # one batched call, not 40


# ------------------------------------------------------------------ 6. model loading and reuse
def test_model_is_loaded_once_stub(fake_st):
    a = get_embedder("sbert"); b = get_embedder("sbert"); c = SBertEmbedder(); d = SBertEmbedder()
    assert a is b and fake_st.loads == 1 and c.m is d.m is a.m
    Assistant(config.FULL); Assistant(config.BASELINE); Assistant(config.FULL)
    assert fake_st.loads == 1                                                       # many assistants, one model load

def test_embedder_stats_track_time_and_volume_stub(fake_st):
    e = get_embedder("sbert"); e.embed_batch(["a b", "c d"]); e.embed("e f")
    s = e.describe()["stats"]
    assert s["calls"] == 2 and s["texts"] == 3 and s["seconds"] >= 0.0


# ------------------------------------------------------------------ 7. model unavailable
def test_explicit_sbert_without_package_raises_clearly(isolated, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)                  # makes the import fail
    monkeypatch.setenv("EMBEDDER", "sbert")
    with pytest.raises(EmbedderUnavailableError) as ei:
        get_embedder()
    assert "pip install sentence-transformers" in str(ei.value) and "EMBEDDER=hash" in str(ei.value)
    assert "sbert" not in E._INSTANCES and "hash" not in E._INSTANCES                # nothing silently substituted

def test_explicit_sbert_with_model_load_failure_raises_clearly(isolated, monkeypatch):
    class Broken:
        def __init__(self, *a, **k): raise OSError("cannot reach huggingface.co")
    mod = types.ModuleType("sentence_transformers"); mod.SentenceTransformer = Broken
    monkeypatch.setitem(sys.modules, "sentence_transformers", mod)
    with pytest.raises(EmbedderUnavailableError) as ei:
        get_embedder("sbert")
    assert "all-MiniLM-L6-v2" in str(ei.value) and "internet" in str(ei.value)

def test_auto_falls_back_loudly(isolated, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with caplog.at_level(logging.WARNING, logger="policypaisa.embeddings"):
        e = get_embedder()
    assert isinstance(e, HashEmbedder) and e.requested == "auto" and e.fallback_reason
    assert "FALLING BACK" in caplog.text and "[AUTOMATIC FALLBACK" in e.label()
    assert Assistant(config.FULL, embedder=e).embedder_info()["fallback_reason"] == e.fallback_reason   # dashboard sees it

def test_explicit_hash_mode_works_without_sentence_transformers(isolated, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("EMBEDDER", "hash")
    r = Assistant(config.FULL).ask(Session(), "What is the meal limit for Grade A?")
    assert "₹900" in r.text


# ------------------------------------------------------------------ 8. reuse, rebuild and no mixing
def test_document_embeddings_are_reused_when_unchanged_stub(fake_st, tmp_path):
    e = get_embedder("sbert"); texts = [f"{t}. {x}" for _, t, x in clauses("v2")]
    m1, i1 = embed_documents(e, texts, cache_dir=tmp_path)
    n = fake_st.texts_encoded
    m2, i2 = embed_documents(e, texts, cache_dir=tmp_path)
    assert (i1["misses"], i1["cache"]) == (len(texts), "cold") and (i2["misses"], i2["hits"], i2["cache"]) == (0, len(texts), "warm")
    assert fake_st.texts_encoded == n and np.allclose(m1, m2)                        # no model call the second time
    texts[3] += " (edited)"
    _, i3 = embed_documents(e, texts, cache_dir=tmp_path)
    assert i3["misses"] == 1 and fake_st.texts_encoded == n + 1                      # only the edited chunk is re-embedded

def test_cache_is_never_shared_between_models_stub(fake_st, tmp_path):
    h, s = get_embedder("hash"), get_embedder("sbert"); texts = [t for _, t, _ in clauses("v2")]
    _, ih = embed_documents(h, texts, cache_dir=tmp_path)
    ms, is_ = embed_documents(s, texts, cache_dir=tmp_path)
    assert is_["misses"] == len(texts) and ms.shape[1] == 384                        # SBERT did not reuse hash vectors
    assert embed_documents(h, texts, cache_dir=tmp_path)[1]["misses"] == 0           # ...and hash still has its own

def test_mismatching_cache_file_is_invalidated_and_rebuilt_stub(fake_st, tmp_path):
    h, s = get_embedder("hash"), get_embedder("sbert"); texts = [t for _, t, _ in clauses("v2")]
    embed_documents(h, texts, cache_dir=tmp_path)
    (tmp_path / E._cache_path(tmp_path, h).name).replace(E._cache_path(tmp_path, s))   # a hash index sitting under SBERT's name
    m, info = embed_documents(s, texts, cache_dir=tmp_path)
    assert info["cache"].startswith("invalidated") and info["misses"] == len(texts) and m.shape[1] == 384
    assert embed_documents(s, texts, cache_dir=tmp_path)[1]["cache"] == "warm"       # rewritten correctly

def test_corrupt_cache_file_is_rebuilt(isolated, tmp_path):
    h = HashEmbedder(); texts = ["alpha beta", "gamma delta"]
    E._cache_path(tmp_path, h).write_bytes(b"not an npz file")
    m, info = embed_documents(h, texts, cache_dir=tmp_path)
    assert info["cache"].startswith("invalidated") and m.shape == (2, 512)

def test_vector_store_refuses_to_mix_models_stub(fake_st):
    h, s = get_embedder("hash"), get_embedder("sbert")
    store = Index("v2", h).store
    with pytest.raises(ValueError, match="dimension"):
        store.search(s.embed("meal limit"), 3)                                       # 384-d query against a 512-d index
    with pytest.raises(ValueError, match="dimension"):
        store.add("x", "text", vec=s.embed("text"))
    with pytest.raises(ValueError, match="Rebuild"):
        store.check_compatible(s)

def test_assistant_set_embedder_rebuilds_index_and_drops_old_cache_stub(fake_st):
    bot = Assistant(config.FULL, embedder=get_embedder("hash")); q = "What is the meal limit for Grade A?"
    bot.ask(Session(), q); assert bot.ask(Session(), q).cache_hit and bot.index.store.dim == 512
    bot.set_embedder(get_embedder("sbert"))
    assert bot.index.store.dim == 384 and bot.index.store.embedder_id.startswith("sbert:")
    assert bot.cache.entries == []                                                   # old-model query vectors discarded
    r = bot.ask(Session(), q)
    assert not r.cache_hit and "₹900" in r.text and bot.ask(Session(), q).cache_hit

def test_stale_assistant_embedder_is_caught_stub(fake_st):
    bot = Assistant(config.FULL, embedder=get_embedder("hash"))
    bot.embedder = get_embedder("sbert")                                             # swapped WITHOUT rebuilding
    with pytest.raises(ValueError, match="Rebuild"):
        bot.ask(Session(), "What is the meal limit for Grade A?")

def test_guarded_cache_skips_vectors_of_other_dimensions(isolated):
    h = HashEmbedder(); c = GuardedCache(h, 0.5); key = ("meals", (), None, "v2")
    c.store(key, np.ones(384, dtype=np.float32) / np.sqrt(384), "old-model answer")
    assert c.lookup(key, h.embed("meal limit"))[0] is None                           # no crash, no cross-model reuse


# ------------------------------------------------------------------ 9-12. existing behaviour with the SBERT code path
@pytest.mark.parametrize("kind", ["hash", "sbert"])
def test_bm25_unchanged_by_embedder_stub(fake_st, kind):
    idx = Index("v2", get_embedder(kind))
    ref = BM25({c: d["text"] for c, d in Index("v2", HashEmbedder()).store.docs.items()})
    assert idx.bm25.search("meal limit grade A", 5) == ref.search("meal limit grade A", 5)
    assert idx.bm25.search("meal limit per day", 1)[0][0] == "§2.1"

@pytest.mark.parametrize("kind", ["hash", "sbert"])
def test_hybrid_retrieval_trim_and_baseline_stub(fake_st, kind):
    from policypaisa.costs import Ledger
    e = get_embedder(kind)
    full = Assistant(config.FULL, embedder=e)._retrieve(Ledger(), "meal limit for Grade A meals daily limit food")
    base = Assistant(config.BASELINE, embedder=e)._retrieve(Ledger(), "meal limit for Grade A")
    assert len(full) == config.OPTIMISED_TOP_K and "§2.1" in full
    assert len(base) == config.BASELINE_TOP_K

def test_cache_and_conversation_with_sbert_path_stub(fake_st):
    bot = Assistant(config.FULL, embedder=get_embedder("sbert")); s = Session()
    r1 = bot.ask(s, "Can I claim a cab from the airport in Kochi?")
    assert r1.llm_calls == 0 and "grade" in r1.text.lower()                          # clarification, no LLM call
    r2 = bot.ask(s, "I am in Grade C")
    assert "₹400" in r2.text and "§3.2" in r2.text                                   # non-metro cab limit for C
    r3 = bot.ask(s, "And what about hotel?")
    assert "₹2000" in r3.text.replace(",", "") and s.state.grade == "C"              # multi-turn state kept
    q = "What is the meal limit for Grade A?"
    assert not bot.ask(Session(), q).cache_hit and bot.ask(Session(), q).cache_hit
    bot.set_version("v1")
    r4 = bot.ask(Session(), q); assert not r4.cache_hit and "₹800" in r4.text        # policy version handling


# ------------------------------------------------------------------ REAL model (skipped unless it actually loads)
@pytest.fixture(scope="module")
def real_sbert():
    pytest.importorskip("sentence_transformers", reason="sentence-transformers is not installed")
    try:
        return SBertEmbedder()
    except EmbedderUnavailableError as e:
        pytest.skip(f"real all-MiniLM-L6-v2 could not be loaded here: {e.short}")

PROBES = [  # (employee wording with no policy keywords, clause that should be found)
    ("Can I get my wife's plane ticket paid back?", "§8.1"),
    ("How long until the money lands in my account?", "§7.4"),
    ("My boss has to sign off on the claim first, right?", "§7.3"),
    ("Is there a cap on what I can spend on an overnight stay in Mumbai?", "§4.1"),
    ("I forgot to file my expenses for two months, is that a problem?", "§7.1"),
]

class TestRealSentenceTransformers:
    def test_real_model_dimension_and_normalisation(self, real_sbert):
        assert real_sbert.dim == 384 and real_sbert.model_id.endswith("all-MiniLM-L6-v2")
        v = real_sbert.embed_batch(["meal limit", "hotel invoice", "taxi receipt"])
        assert v.shape == (3, 384) and np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-4)

    def test_real_model_is_semantic_not_lexical(self, real_sbert):
        q = real_sbert.embed("Can I claim my spouse's flight?")
        family = real_sbert.embed("Travel costs of family members are not reimbursable.")
        meals = real_sbert.embed("Daily meal limit during business travel.")
        assert float(q @ family) > float(q @ meals)

    def test_real_model_paraphrase_retrieval(self, real_sbert):
        idx = Index("v2", real_sbert); hits = 0
        for query, clause in PROBES:
            top3 = [d for d, _ in idx.store.search(real_sbert.embed(query), 3)]
            hits += clause in top3
        assert hits >= 4, f"only {hits}/5 paraphrase probes found their clause in the top 3"

    def test_real_model_full_pipeline_still_answers(self, real_sbert):
        bot = Assistant(config.FULL, embedder=real_sbert)
        r = bot.ask(Session(), "What is the meal limit for Grade A?")
        assert "₹900" in r.text and "§2.1" in r.sources
