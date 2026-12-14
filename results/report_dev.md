# Evaluation (dev set: 20 conversations, 49 turns)

**LLM provider:** gemini · small=`gemini-3.1-flash-lite` · large=`gemini-3.5-flash-lite`.

**Embedding model:** hash-512 (512-d, n/a) [AUTOMATIC FALLBACK: sentence-transformers is not installed] (requested: auto). Embedding runs locally; the 'embedding' ledger line is a placeholder API-price assumption, not a measured cost. Measured local embedding time this run: 354 texts in 0.12 s (documents + queries, all configurations).

Cost per conversation in USD. 'Variable' = LLM + embeddings + vector DB + retrieval + rerank. 'Fully loaded' also adds the ingestion and hosting share (see config.UNIT assumptions).

| Config | Variable $/conv | Saving (variable) | Fully loaded $/conv | Saving (loaded) | Answer acc. | Acc. change (pts) | Conv. success | Cache hits | LLM calls | p50 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 0.00312 | 0.0% | 0.00803 | 0.0% | 68.8% | +0.0 | 35% | 0 | 69 | 1027.7 |
| +state | 0.00149 | 52.1% | 0.00641 | 20.2% | 65.6% | -3.1 | 60% | 0 | 23 | 565.2 |
| +trim | 0.00200 | 35.9% | 0.00691 | 13.9% | 56.2% | -12.5 | 25% | 0 | 63 | 1174.6 |
| +cache | 0.00261 | 16.3% | 0.00752 | 6.3% | 68.8% | +0.0 | 20% | 7 | 53 | 979.1 |
| +routing | 0.00201 | 35.5% | 0.00692 | 13.8% | 84.4% | +15.6 | 15% | 0 | 75 | 1516.1 |
| +rules | 0.00304 | 2.6% | 0.00795 | 1.0% | 93.8% | +25.0 | 45% | 0 | 64 | 1123.0 |
| full | 0.00052 | 83.4% | 0.00543 | 32.4% | 96.9% | +28.1 | 95% | 8 | 23 | 0.6 |

## Cache safety (16 look-alike pairs, threshold 0.7)

| Cache | Wrong reuses | Missed reuses | Correct |
|---|---|---|---|
| guarded | 0 | 0 | 16 |
| naive | 10 | 1 | 5 |

## Cost breakdown per conversation (USD): baseline vs full

| Category | baseline | full |
|---|---|---|
| llm_input | 0.001933 | 0.000320 |
| llm_output | 0.000819 | 0.000182 |
| context_processing | 0.000336 | 0.000000 |
| embedding | 0.000001 | 0.000001 |
| vector_db | 0.000001 | 0.000001 |
| retrieval | 0.000005 | 0.000002 |
| rerank | 0.000025 | 0.000011 |
| ingestion_share | 0.000012 | 0.000012 |
| infra_share | 0.004900 | 0.004900 |

Data are synthetic and cache savings depend on the repeat rate in the conversations (see scripts/make_dataset.py).