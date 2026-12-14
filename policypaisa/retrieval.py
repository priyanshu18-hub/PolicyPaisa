"""Vector store (NumPy cosine search; swap for FAISS at larger scale), BM25, hybrid fusion and a compact reranker."""
import math, re
from collections import Counter
import numpy as np
from . import config
from .embeddings import STOP

def _toks(t):
    return [w for w in re.findall(r"[a-z0-9§₹]+", t.lower()) if w not in STOP]

class VectorStore:
    """NumPy cosine search. Remembers which embedder built it and refuses to mix vectors from different models."""
    def __init__(self, embedder):
        self.embedder = embedder; self.ids = []; self.vecs = None; self.docs = {}
        self.embedder_id = getattr(embedder, "model_id", None); self.dim = None

    def check_compatible(self, embedder):
        """Raise if `embedder` is not the model that built this index (a rebuild is required)."""
        eid = getattr(embedder, "model_id", None)
        if eid != self.embedder_id:
            raise ValueError(f"Index was built with embedder {self.embedder_id!r} but queries use {eid!r}. "
                             f"Rebuild the index (Assistant.set_embedder does this).")

    def add(self, doc_id, text, meta=None, vec=None):
        v = self.embedder.embed(text) if vec is None else np.asarray(vec, dtype=np.float32)
        if self.dim is not None and v.shape != (self.dim,):
            raise ValueError(f"Vector of shape {v.shape} does not match the index dimension {self.dim} "
                             f"(embedder {self.embedder_id!r}); never mix embedding models in one index.")
        self.dim = v.shape[0]
        self.ids.append(doc_id); self.docs[doc_id] = {"text": text, **(meta or {})}
        self.vecs = v[None, :] if self.vecs is None else np.vstack([self.vecs, v])

    def search(self, qvec, k, where=None):
        if self.vecs is not None and np.shape(qvec) != (self.dim,):
            raise ValueError(f"Query vector shape {np.shape(qvec)} does not match the index dimension {self.dim} "
                             f"(index built with {self.embedder_id!r}). Rebuild the index after changing the embedding model.")
        sims = self.vecs @ qvec
        order = np.argsort(-sims)
        out = []
        for i in order:
            d = self.ids[i]
            if where and any(self.docs[d].get(a) != b for a, b in where.items()): continue
            out.append((d, float(sims[i])))
            if len(out) == k: break
        return out

class BM25:
    def __init__(self, docs: dict, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.toks = {d: _toks(t) for d, t in docs.items()}
        self.avg = sum(len(t) for t in self.toks.values()) / max(1, len(self.toks))
        self.df = Counter(w for t in self.toks.values() for w in set(t))
        self.n = len(self.toks)

    def search(self, query, k):
        q = _toks(query); scores = {}
        for d, t in self.toks.items():
            tf = Counter(t); s = 0.0
            for w in q:
                if w not in tf: continue
                idf = math.log(1 + (self.n - self.df[w] + .5) / (self.df[w] + .5))
                s += idf * tf[w] * (self.k1 + 1) / (tf[w] + self.k1 * (1 - self.b + self.b * len(t) / self.avg))
            scores[d] = s
        return sorted(scores.items(), key=lambda x: -x[1])[:k]

def rrf(rank_lists, k=60):
    """Reciprocal rank fusion of several ranked id lists."""
    s = Counter()
    for lst in rank_lists:
        for r, (d, _) in enumerate(lst):
            s[d] += 1 / (k + r + 1)
    return [d for d, _ in s.most_common()]

class Reranker:
    """Compact reranker: embedding similarity blended with exact term overlap. Set RERANKER=cross to use a cross-encoder."""
    def __init__(self, embedder):
        self.embedder = embedder
    def rerank(self, query, qvec, cands, store):
        qt = set(_toks(query)); scored = []
        for d in cands:
            dt = set(_toks(store.docs[d]["text"] + " " + store.docs[d].get("title", "")))
            overlap = len(qt & dt) / max(1, len(qt))
            sim = float(store.vecs[store.ids.index(d)] @ qvec)
            scored.append((d, 0.6 * sim + 0.4 * overlap))
        return [d for d, _ in sorted(scored, key=lambda x: -x[1])]
