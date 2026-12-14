# PolicyPaisa (Team TraceForge, CODERED'26, Galent PS 01)

A cost-aware RAG assistant for employee **reimbursement** questions. It answers multi-turn questions from a written
policy, shows its source, records the cost of every stage, and proves each saving against a basic-RAG baseline.

## Status: what is real and what is not
| Part | State |
|---|---|
| RAG (embeddings, vector store, BM25, rerank), multi-turn memory | Built, tested |
| Semantic embeddings (Sentence Transformers `all-MiniLM-L6-v2`) with hash fallback, model-aware index and embedding cache | Built; stub-tested offline. **Real-model tests and benchmark must be run on a machine that can download the model** (see below) |
| Cost ledger (LLM, context, embedding, vector DB, retrieval, rerank, ingestion + infra share) | Built, tested |
| 5 optimisations behind flags: state, trim, cache, routing, rules | Built, tested |
| Guarded cache + look-alike safety test | Built, tested (0 wrong reuses; a similarity-only cache gets many wrong) |
| Evaluation runner with ablations, dev/test split | Built |
| Chat + cost dashboard (`app.py`) | Built, smoke-tested |
| **Real LLM accuracy and cost numbers** | **NOT DONE: needs your API key.** Everything runs offline on a mock model that only exercises the plumbing. |
| Price table | **Placeholders.** Put in your provider's current prices before quoting any cost. |

**Do not quote the mock results as findings.** Token counts and the cost mechanics are real, accuracy under the mock is not.

## Run it
```bash
pip install -r requirements.txt
python scripts/build_policy.py        # writes data/policy_v1.md, policy_v2.md
python scripts/make_dataset.py        # synthetic dev/test conversations + look-alike cache pairs
python -m pytest -q tests -rs         # existing + embedding tests (real-model tests skip, with a reason, if SBERT is unavailable)
python scripts/run_eval.py --split test   # baseline vs each optimisation vs full
python scripts/run_eval.py --tune         # cache-threshold sweep on the DEV set
streamlit run app.py                      # chat with a live cost comparison
python -m policypaisa.cli                 # terminal chat (add --baseline for the basic stack)
```
## Embeddings (semantic by default)
`EMBEDDER` selects the embedder (read each time an assistant is created):

| Value | Behaviour |
|---|---|
| `sbert` | Sentence Transformers `sentence-transformers/all-MiniLM-L6-v2` (384-d). If the package or model is unavailable it **raises a clear error**; it never silently uses hash. |
| `hash` | The original offline hashed n-gram embedder (512-d). Needs no downloads; weak on synonyms. |
| unset / `auto` | Prefer SBERT. If unavailable, fall back to hash **loudly**: a log warning, plus an "AUTOMATIC FALLBACK" notice in the CLI, the eval report and the dashboard banner. |

Optional: `EMBED_DEVICE=cpu|cuda` (default: CPU unless a working GPU is detected), `EMBED_CACHE_DIR=<dir>|off`.
The first SBERT run downloads the model (about 90 MB) and needs internet; afterwards it is cached locally by Hugging Face.

How it stays safe: the model is loaded once per process and shared; documents and queries use the same model and are L2-normalised
(dot product = cosine); the vector store records its embedder and refuses queries of another model/dimension; document vectors are
cached on disk in `.embedding_cache/`, one file per model, keyed by the SHA-256 of each chunk's text and validated against the model id and
dimension, so unchanged policy text is not re-embedded, edited chunks are, and hash vectors are never reused for SBERT (or the reverse).
`Assistant.set_embedder(...)` rebuilds the index and discards cached query vectors of the old model. The `.embedding_cache/` folder is safe to delete.

**Cost.** Both embedders run locally, so there is **no per-token embedding API charge**. The ledger's `embedding` line still uses
`config.UNIT["embed_per_1k_tokens"]`, which is a placeholder for a hosted-API price (kept so the baseline-vs-optimised comparison is unchanged); it is not a
measurement. What is measured is wall-clock embedding time (`embedder.stats`, printed in the eval report and shown in the dashboard) and, with
`scripts/bench_retrieval.py`, indexing time and retrieval latency per embedder. The cache threshold (`CACHE_THRESHOLD`, default 0.70) was tuned on the hash
embedder; run `python scripts/run_eval.py --tune` after switching to SBERT and pick a threshold from that sweep.

## Retrieval benchmark
`python scripts/bench_retrieval.py` runs identical policy text and questions through each embedder (hit@1, hit@3, MRR for vector-only, BM25-only and
the shipped hybrid, plus latency) and writes `results/retrieval_benchmark.md/.json`. An embedder that cannot load is reported as NOT RUN, never estimated.
It uses every answer turn with an expected clause in the chosen split, plus 16 hand-written paraphrase probes in `data/retrieval_probes.jsonl`
(small and unvalidated by anyone but the author: indicative only).

## Switch to a real model (do this next)
1. `cp .env.example .env`, fill in key, model names **and current prices**, then `export $(cat .env | xargs)`.
2. Re-run `scripts/run_eval.py --split test`. Accuracy now means something. Expect some verification fallbacks; they are reported.
3. Embeddings: `sentence-transformers` is now in `requirements.txt`; see *Embeddings* above, and re-tune the cache threshold with `--tune`.

## How it works
`ask()` in `policypaisa/pipeline.py`: **state** (topic, grade, city type, amount, no LLM) → **clarify** if a fact is missing (no LLM) →
**guarded cache** (topic + relevant facts + amount + policy version must match exactly, then embedding similarity) → **retrieve**
(hybrid BM25 + vectors, rerank, top 3) → **rules** (limits and arithmetic in code) → **route** (small model for routine, large for hard) →
**verify** (every number must come from the rule engine or the user, a clause must be cited; otherwise rule-based fallback) → **log cost**.
API failures: bounded retries with backoff on 429/503, then the rule engine answers if it can, else a clear "contact HR" message.

Baseline (all flags off): vector top 10 → rerank → all 10 chunks + full history → large model, plus an LLM call to rewrite every follow-up question.

## Honest limits
- Policy, conversations and pairs are **synthetic**. The cache saving depends on how often questions repeat (`make_dataset.py`).
- The test policy has only 13 clauses, so the baseline's top 10 is almost the whole policy. A larger policy will make trimming matter more AND make retrieval errors more likely. Add clauses and re-run.
- The hash embedder (and the mock LLM) are weak on synonyms (e.g. "spouse's flight" vs "family members"); SBERT is meant to address this, but that is only claimed where `scripts/bench_retrieval.py` and the real-model tests were actually run with SBERT. `+trim` alone lost accuracy there under hash; the full pipeline's query hints fix it. Report both.
- Embedding-model revisions are not tracked: if Hugging Face updates `all-MiniLM-L6-v2` under the same name, delete `.embedding_cache/`.
- Infra/ingestion shares are assumptions (`config.UNIT`); the report shows variable and fully-loaded savings separately.
- Mock-only so far: no real latency, no real concurrency test. Scalability still needs a load test.
- Synthetic employee data only. No real HR data, no production integration.

## Layout
`policypaisa/` package · `scripts/` · `data/` · `tests/` · `app.py` · `results/` (generated reports)
