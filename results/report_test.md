# Evaluation (test set: 10 conversations, 27 turns)

**LLM provider:** gemini · small=`gemini-3.1-flash-lite` · large=`gemini-3.5-flash-lite`.

**Embedding model:** hash-512 (512-d, n/a) [AUTOMATIC FALLBACK: sentence-transformers is not installed] (requested: auto). Embedding runs locally; the 'embedding' ledger line is a placeholder API-price assumption, not a measured cost. Measured local embedding time this run: 61 texts in 0.03 s (documents + queries, all configurations).

Cost per conversation in USD. 'Variable' = LLM + embeddings + vector DB + retrieval + rerank. 'Fully loaded' also adds the ingestion and hosting share (see config.UNIT assumptions).

| Config | Variable $/conv | Saving (variable) | Fully loaded $/conv | Saving (loaded) | Answer acc. | Acc. change (pts) | Conv. success | Cache hits | LLM calls | p50 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 0.00347 | 0.0% | 0.00888 | 0.0% | 41.2% | +0.0 | 0% | 0 | 37 | 1037.7 |
| full | 0.00059 | 83.0% | 0.00600 | 32.4% | 100.0% | +58.8 | 100% | 5 | 12 | 0.9 |

## Cache safety (16 look-alike pairs, threshold 0.7)

| Cache | Wrong reuses | Missed reuses | Correct |
|---|---|---|---|
| guarded | 0 | 0 | 16 |
| naive | 10 | 1 | 5 |

## Cost breakdown per conversation (USD): baseline vs full

| Category | baseline | full |
|---|---|---|
| llm_input | 0.002163 | 0.000351 |
| llm_output | 0.000886 | 0.000223 |
| context_processing | 0.000387 | 0.000000 |
| embedding | 0.000001 | 0.000001 |
| vector_db | 0.000001 | 0.000001 |
| retrieval | 0.000005 | 0.000002 |
| rerank | 0.000027 | 0.000012 |
| ingestion_share | 0.000014 | 0.000014 |
| infra_share | 0.005400 | 0.005400 |

Data are synthetic and cache savings depend on the repeat rate in the conversations (see scripts/make_dataset.py).