"""Embedders.

Selection (environment variable EMBEDDER, read each time get_embedder() is called):
  EMBEDDER=sbert   Sentence Transformers (sentence-transformers/all-MiniLM-L6-v2). If the package or the model is
                   unavailable this RAISES EmbedderUnavailableError. It never silently falls back to hash.
  EMBEDDER=hash    Offline hashed word + character n-gram embedder (no downloads; weak on synonyms).
  unset / auto     Prefer SBERT; if it is unavailable fall back to hash and say so (log warning, `fallback_reason`,
                   and the dashboard / CLI / report banner).

Both embedders expose the same interface (embed, embed_batch, model_id, dim, describe) and return L2-normalised
float32 vectors, so a dot product is cosine similarity. Vectors from different embedders must never be mixed:
`model_id` identifies the model and is checked by the vector store, the cache and the on-disk embedding cache.
"""
import hashlib, json, logging, os, re, time
from pathlib import Path
import numpy as np

log = logging.getLogger("policypaisa.embeddings")

DIM = 512                                              # hash embedder dimension
SBERT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
STOP = set("a an the is are of for to in on and or my me i can do does what how much it that this be at".split())
CACHE_FORMAT = 1


class EmbedderUnavailableError(RuntimeError):
    """Raised when an explicitly requested embedder cannot be used. `short` is a one-line reason for banners."""
    def __init__(self, message, short=None):
        super().__init__(message)
        self.short = short or message


def _h(tok):
    return int(hashlib.md5(tok.encode()).hexdigest()[:8], 16)


class _Embedder:
    name = model_id = ""
    dim = 0
    device = "n/a"
    local = True                       # runs on this machine: no per-token API fee is paid

    def __init__(self):
        self.stats = {"calls": 0, "texts": 0, "seconds": 0.0}   # measured wall-clock time spent embedding
        self.requested = None          # what the user asked for: sbert / hash / auto
        self.fallback_reason = None    # set only when auto-selection had to fall back to hash

    def _encode(self, texts):          # -> float32 array (n, dim), L2-normalised
        raise NotImplementedError

    def embed_batch(self, texts):
        texts = list(texts)
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        t0 = time.perf_counter()
        out = np.asarray(self._encode(texts), dtype=np.float32)
        self.stats["calls"] += 1; self.stats["texts"] += len(texts); self.stats["seconds"] += time.perf_counter() - t0
        return out

    def embed(self, text):
        return self.embed_batch([text])[0]

    def describe(self):
        return {"name": self.name, "model_id": self.model_id, "dim": self.dim, "device": self.device,
                "requested": self.requested, "fallback_reason": self.fallback_reason, "stats": dict(self.stats)}

    def label(self):
        s = f"{self.model_id} ({self.dim}-d, {self.device})"
        return s + f" [AUTOMATIC FALLBACK: {self.fallback_reason}]" if self.fallback_reason else s


class HashEmbedder(_Embedder):
    name = "hash-512"
    model_id = "hash-512"
    dim = DIM

    def _one(self, text):
        v = np.zeros(DIM, dtype=np.float32)
        words = [w for w in re.findall(r"[a-z0-9§₹.]+", text.lower()) if w not in STOP]
        for w in words:
            v[_h("w:" + w) % DIM] += 1.0
            padded = f"<{w}>"
            for i in range(len(padded) - 2):
                v[_h("c:" + padded[i:i + 3]) % DIM] += 0.35
        n = np.linalg.norm(v)
        return v / n if n else v

    def _encode(self, texts):
        return np.vstack([self._one(t) for t in texts])


_MODELS = {}   # (model name, device) -> loaded SentenceTransformer: the model is loaded once per process


def _pick_device():
    forced = os.getenv("EMBED_DEVICE", "").strip().lower()
    if forced:
        return forced
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"                       # CPU unless a working GPU is detected


def _load_sbert(model_name, device):
    key = (model_name, device)
    if key in _MODELS:
        return _MODELS[key]
    try:
        from sentence_transformers import SentenceTransformer
    except Exception as e:
        raise EmbedderUnavailableError(
            f"Sentence Transformers is not available: the 'sentence-transformers' package could not be imported "
            f"({type(e).__name__}: {e}). Install it with: pip install sentence-transformers  "
            f"(or set EMBEDDER=hash to use the offline hash embedder).",
            short="sentence-transformers is not installed") from e
    try:
        model = SentenceTransformer(model_name, device=device)
    except Exception as e:
        raise EmbedderUnavailableError(
            f"Could not load the model '{model_name}' on {device} ({type(e).__name__}: {e}). The first run needs "
            f"internet access to download it (about 90 MB) and it is then cached locally. If you are offline, "
            f"download it once on a connected machine, or set EMBEDDER=hash.",
            short=f"model {model_name} could not be loaded ({type(e).__name__})") from e
    _MODELS[key] = model
    return model


class SBertEmbedder(_Embedder):
    name = "sbert-minilm"

    def __init__(self, model_name=SBERT_MODEL, device=None, batch_size=32):
        super().__init__()
        self.model_name = model_name
        self.model_id = f"sbert:{model_name}"
        self.device = device or _pick_device()
        self.batch_size = batch_size
        self.m = _load_sbert(model_name, self.device)          # raises EmbedderUnavailableError, never falls back
        self.dim = int(self.m.get_sentence_embedding_dimension())

    def _encode(self, texts):
        # Queries and documents go through this one method, so they always use the same model, settings and dimension.
        return self.m.encode(texts, batch_size=self.batch_size, normalize_embeddings=True,
                             convert_to_numpy=True, show_progress_bar=False).astype(np.float32)


_INSTANCES = {}   # requested kind -> embedder instance (so the model is never re-created)


def reset_embedder_cache():
    """Forget the shared embedder instances (loaded models stay in memory). Mainly for tests."""
    _INSTANCES.clear()


def get_embedder(kind=None):
    req = (kind or os.getenv("EMBEDDER", "auto")).strip().lower() or "auto"
    if req not in ("sbert", "hash", "auto"):
        raise ValueError(f"EMBEDDER must be 'sbert', 'hash' or 'auto' (got {req!r}).")
    if req in _INSTANCES:
        return _INSTANCES[req]
    if req == "hash":
        emb = HashEmbedder()
    elif req == "sbert":
        emb = SBertEmbedder()                                   # explicit: errors propagate
    else:
        try:
            emb = SBertEmbedder()
        except EmbedderUnavailableError as e:
            emb = HashEmbedder()
            emb.fallback_reason = e.short
            log.warning("EMBEDDER=auto: Sentence Transformers is unavailable, FALLING BACK to the hash embedder "
                        "(weak on synonyms). Reason: %s", e)
    emb.requested = req
    log.info("Active embedder: %s", emb.label())
    _INSTANCES[req] = emb
    return emb


# ---------------------------------------------------------------------------------------------------------------
# On-disk reuse of DOCUMENT embeddings. One file per embedding model; every file records the model id and dimension,
# and a file that does not match the active embedder is ignored (and rewritten), so vectors from different models
# are never mixed. Keys are SHA-256 of the exact chunk text, so edited documents are re-embedded automatically.

def default_cache_dir():
    v = os.getenv("EMBED_CACHE_DIR")
    if v and v.strip().lower() in ("off", "none", "0"):
        return None
    if v:
        return Path(v)
    from . import config
    return config.ROOT / ".embedding_cache"


def _cache_path(d, embedder):
    return Path(d) / (re.sub(r"[^A-Za-z0-9._-]+", "_", embedder.model_id) + ".npz")


def _load_cache(path, embedder):
    if not path.exists():
        return {}, "cold"
    try:
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["meta"]))
            keys, vecs = [str(k) for k in z["keys"]], np.asarray(z["vecs"], dtype=np.float32)
        if meta.get("format") != CACHE_FORMAT or meta.get("model_id") != embedder.model_id or meta.get("dim") != embedder.dim:
            log.info("Embedding cache %s was built with %s (dim %s), not %s (dim %s): ignoring and rebuilding.",
                     path.name, meta.get("model_id"), meta.get("dim"), embedder.model_id, embedder.dim)
            return {}, "invalidated(model mismatch)"
        if vecs.ndim != 2 or vecs.shape != (len(keys), embedder.dim):
            return {}, "invalidated(bad shape)"
        return dict(zip(keys, vecs)), "warm"
    except Exception as e:
        log.warning("Embedding cache %s is unreadable (%s): rebuilding.", path.name, e)
        return {}, "invalidated(unreadable)"


def _save_cache(path, embedder, stored):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        keys = list(stored)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as fh:
            np.savez(fh, keys=np.array(keys), vecs=np.vstack([stored[k] for k in keys]).astype(np.float32),
                     meta=np.array(json.dumps({"format": CACHE_FORMAT, "model_id": embedder.model_id, "dim": embedder.dim})))
        os.replace(tmp, path)
    except OSError as e:               # a read-only disk must never break answering
        log.warning("Could not write the embedding cache (%s); continuing without it.", e)


def embed_documents(embedder, texts, use_cache=True, cache_dir=None):
    """Embed document chunks, reusing cached vectors for unchanged text under the same model.
    Returns (matrix[n, dim], info) where info reports hits, misses and measured seconds."""
    t0 = time.perf_counter(); texts = list(texts)
    keys = [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in texts]
    path, stored, status = None, {}, "disabled"
    d = (Path(cache_dir) if cache_dir else default_cache_dir()) if use_cache else None
    if d is not None:
        path = _cache_path(d, embedder); stored, status = _load_cache(path, embedder)
    todo = {}
    for k, t in zip(keys, texts):
        if k not in stored:
            todo.setdefault(k, t)
    embed_s = 0.0
    if todo:
        e0 = time.perf_counter()
        for k, v in zip(todo, embedder.embed_batch(list(todo.values()))):
            stored[k] = v
        embed_s = time.perf_counter() - e0
        if path is not None:
            _save_cache(path, embedder, stored)
    mat = np.vstack([stored[k] for k in keys]) if keys else np.zeros((0, embedder.dim), dtype=np.float32)
    info = {"model_id": embedder.model_id, "dim": embedder.dim, "n": len(texts), "misses": len(todo),
            "hits": len(set(keys)) - len(todo), "cache": status, "embed_seconds": embed_s,
            "total_seconds": time.perf_counter() - t0}
    return mat, info
