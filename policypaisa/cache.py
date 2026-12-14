"""Guarded semantic cache. An answer is reused only if ALL of these match:
   1. the same topic and the same relevant facts (grade, city type, amount) and the same policy version, and
   2. the question embedding is close enough (cosine >= threshold).
NaiveSemanticCache (similarity only) exists so the evaluation can show why the guard is needed."""
import numpy as np
from . import config

class GuardedCache:
    def __init__(self, embedder, threshold=None):
        self.embedder = embedder
        self.threshold = config.CACHE_THRESHOLD if threshold is None else threshold
        self.entries = []   # dicts: key, vec, answer

    @staticmethod
    def make_key(topic, facts, amount, version):
        from .rules import required_facts
        rel = tuple((k, facts.get(k)) for k in required_facts(topic))
        amt = amount if topic in ("meals", "cab", "hotel", "mobile") else None
        return (topic, rel, amt, version)

    def lookup(self, key, qvec):
        ans, sim, _ = self.lookup_full(key, qvec)
        return ans, sim

    def lookup_full(self, key, qvec):
        best, best_sim = None, -1.0
        for e in self.entries:
            if e["key"] != key: continue            # guard: facts + version must match exactly
            if e["vec"].shape != qvec.shape: continue   # guard: never compare vectors from different embedding models
            sim = float(e["vec"] @ qvec)
            if sim > best_sim: best, best_sim = e, sim
        if best is not None and best_sim >= self.threshold:
            return best["answer"], best_sim, best.get("meta", {})
        return None, best_sim, {}

    def store(self, key, qvec, answer, meta=None):
        self.entries.append({"key": key, "vec": qvec, "answer": answer, "meta": meta or {}})

class NaiveSemanticCache:
    def __init__(self, threshold=None):
        self.threshold = config.CACHE_THRESHOLD if threshold is None else threshold
        self.entries = []
    def lookup(self, qvec):
        best, best_sim = None, -1.0
        for e in self.entries:
            if e["vec"].shape != qvec.shape: continue
            sim = float(e["vec"] @ qvec)
            if sim > best_sim: best, best_sim = e, sim
        return (best["answer"], best_sim) if best is not None and best_sim >= self.threshold else (None, best_sim)
    def store(self, qvec, answer):
        self.entries.append({"vec": qvec, "answer": answer})
