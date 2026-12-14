"""Run the experiment:   python scripts/run_eval.py [--split test|dev] [--tune] [--only baseline,full] [--limit N]
Writes results/results_<split>.csv and results/report_<split>.md"""
import argparse, sys
sys.path.insert(0, ".")
from policypaisa import config, evalkit
from policypaisa.embeddings import get_embedder

ap = argparse.ArgumentParser()
ap.add_argument("--split", default="test"); ap.add_argument("--tune", action="store_true")
ap.add_argument("--only", default=""); ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--timeout", type=float, default=20.0)
a = ap.parse_args()
config.REQUEST_TIMEOUT = a.timeout
config.RESULTS.mkdir(exist_ok=True)
if config.LLM_PROVIDER == "mock":
    print("\nWARNING: LLM_PROVIDER=mock. The mock is a plumbing simulator: token counts and cost mechanics are real, "
          "but ACCURACY NUMBERS ARE NOT MEANINGFUL. Configure .env with a real model for reportable results.\n")
emb = get_embedder()                      # EMBEDDER=sbert raises a clear error here if SBERT is unavailable
print(f"Embedding model: {emb.label()}  (requested: {emb.requested})", flush=True)
print(f"LLM provider: {config.LLM_PROVIDER} ({config.SMALL_MODEL} / {config.LARGE_MODEL}), timeout={config.REQUEST_TIMEOUT}s", flush=True)

if a.tune:
    print("Cache threshold sweep on the DEV set (pick the lowest threshold with 0 wrong reuses):")
    print(f"{'thr':>5} {'cache hits':>10} {'guarded wrong':>14} {'naive wrong':>12} {'guarded missed':>15}")
    dev = evalkit.load("conversations_dev.jsonl")
    for th in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95):
        config.CACHE_THRESHOLD = th
        r = evalkit.run_set(config.FULL, dev, version="v2"); s = evalkit.cache_safety(th)
        print(f"{th:>5} {r['cache_hits']:>10} {s['guarded']['wrong']:>14} {s['naive']['wrong']:>12} {s['guarded']['missed']:>15}")
    sys.exit()

def show_progress(i, total, label, calls, errors):
    print(f"  [{label}] {i}/{total} conversations · {calls} LLM calls · {errors} errors", flush=True)

only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
out = evalkit.run_and_save(a.split, only=only, version="v2", emb=emb, limit=a.limit or None, on_progress=show_progress)
print("\n" + out["report"])
