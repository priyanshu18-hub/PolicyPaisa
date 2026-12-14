"""Retrieval benchmark on IDENTICAL policy text and questions, one run per embedder.

    python scripts/bench_retrieval.py [--embedders hash,sbert] [--split test] [--out results/retrieval_benchmark]

Two question sets:
  conversations  every answer turn of data/conversations_<split>.jsonl that names an expected clause. The query is built
                 exactly as the optimised pipeline builds it (message + the topic hint), after replaying the conversation.
  probes         data/retrieval_probes.jsonl: 16 paraphrased questions WITHOUT policy keywords (hand-written, small,
                 indicative only; ground truth is the author's, not independently validated).
Metrics: hit@1, hit@3 and MRR for vector-only, BM25-only and the shipped hybrid (BM25 + vector -> RRF -> rerank),
plus measured latency. An embedder that cannot be loaded is reported as NOT RUN with the reason; nothing is invented."""
import argparse, json, statistics, sys, time
sys.path.insert(0, ".")
from policypaisa import config, rules
from policypaisa.config import Flags
from policypaisa.costs import Ledger
from policypaisa.embeddings import get_embedder, embed_documents, EmbedderUnavailableError, reset_embedder_cache
from policypaisa.pipeline import Assistant, Session
from policypaisa.policy_data import clauses
from policypaisa import evalkit

PIPE = Flags(state=True, trim=True, rules=True, routing=True)      # the optimised pipeline, cache off


def _rank(order, clause):
    return order.index(clause) + 1 if clause in order else None


def _agg(ranks):
    n = len(ranks)
    return {"n": n, "hit1": sum(r == 1 for r in ranks) / n, "hit3": sum(r is not None and r <= 3 for r in ranks) / n,
            "mrr": sum(1 / r for r in ranks if r) / n}


def build_cases(split):
    """[(set name, query, expected clause)] with conversation queries built by replaying the real pipeline state."""
    bot = Assistant(PIPE, embedder=get_embedder("hash"))              # state tracking only; no embedding needed here
    cases = []
    for c in evalkit.load(f"conversations_{split}.jsonl"):
        sess = Session()
        for t in c["turns"]:
            bot.ask(sess, t["user"])
            if t["expect"]["kind"] == "answer" and t["expect"].get("clause"):
                cases.append(("conversations", f"{t['user']} {rules.QUERY_HINT.get(sess.state.topic, sess.state.topic)}", t["expect"]["clause"]))
    for line in (config.DATA / "retrieval_probes.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            p = json.loads(line); cases.append(("probes", p["q"], p["clause"]))
    return cases


def run_one(kind, cases):
    t0 = time.perf_counter()
    try:
        emb = get_embedder(kind)
    except EmbedderUnavailableError as e:
        return {"kind": kind, "status": "NOT RUN", "reason": e.short}
    load_s = time.perf_counter() - t0
    texts = [f"{t}. {x}" for _, t, x in clauses(config.ACTIVE_VERSION)]
    _, info = embed_documents(emb, texts, use_cache=False)            # cold, uncached: the honest one-off indexing cost
    bot = Assistant(PIPE, embedder=emb); store = bot.index.store
    old_k = config.OPTIMISED_TOP_K; config.OPTIMISED_TOP_K = 99        # get the full hybrid ordering, then cut to top 3 below
    ranks = {s: {"vector": [], "bm25": [], "hybrid": []} for s in ("conversations", "probes")}
    per_query, lat, lat_embed = [], [], []
    try:
        bot._retrieve(Ledger(), "warm up")                              # exclude one-off warm-up from latency
        for sname, q, clause in cases:
            e0 = time.perf_counter(); qv = emb.embed(q); lat_embed.append(1000 * (time.perf_counter() - e0))
            vec = [d for d, _ in store.search(qv, 99, where={"version": bot.version})]
            kw = [d for d, s in bot.index.bm25.search(q, 99) if s > 0]
            h0 = time.perf_counter(); hyb = bot._retrieve(Ledger(), q); lat.append(1000 * (time.perf_counter() - h0))
            for name, order in (("vector", vec), ("bm25", kw), ("hybrid", hyb)):
                ranks[sname][name].append(_rank(order, clause))
            per_query.append({"set": sname, "q": q, "expect": clause, "hybrid_top3": hyb[:3], "vector_top3": vec[:3]})
    finally:
        config.OPTIMISED_TOP_K = old_k
    lat_s = sorted(lat)
    return {"kind": kind, "status": "ok", "model_id": emb.model_id, "dim": emb.dim, "device": emb.device,
            "fallback": emb.fallback_reason, "model_load_s": load_s, "index_chunks": info["n"], "index_embed_s": info["embed_seconds"],
            "metrics": {s: {m: _agg(r) for m, r in ranks[s].items()} for s in ranks},
            "latency_ms": {"retrieve_mean": statistics.mean(lat), "retrieve_p50": statistics.median(lat),
                           "retrieve_p95": lat_s[max(0, int(0.95 * len(lat_s)) - 1)], "query_embed_mean": statistics.mean(lat_embed)},
            "queries": per_query}


def render(runs, split, ncases):
    L = [f"# Retrieval benchmark ({config.ACTIVE_VERSION} policy, {split} conversations)", "",
         "Same 13 policy clauses and the same questions for every embedder. Random top-3 over 13 clauses would hit about 23%.",
         "Vector-only and BM25-only rank all clauses; hybrid = BM25 + vector -> RRF -> rerank over 10 candidates (as shipped).", ""]
    ok = [r for r in runs if r["status"] == "ok"]
    for r in runs:
        if r["status"] != "ok":
            L += [f"**{r['kind']}: NOT RUN** ({r['reason']}). No numbers are reported for it.", ""]
    for sname, title in (("conversations", f"Conversation turns ({ncases['conversations']} answer turns with an expected clause)"),
                         ("probes", f"Paraphrase probes ({ncases['probes']} hand-written questions, indicative only)")):
        L += [f"## {title}", "", "| Embedder | Ranker | hit@1 | hit@3 | MRR |", "|---|---|---|---|---|"]
        for r in ok:
            for m in ("vector", "bm25", "hybrid"):
                a = r["metrics"][sname][m]
                L.append(f"| {r['model_id']} | {m} | {100*a['hit1']:.1f}% | {100*a['hit3']:.1f}% | {a['mrr']:.3f} |")
        L.append("")
    L += ["## Cost and speed (measured on this machine)", "", "| Embedder | Device | Model load s | Index 13 chunks s (cold) | Query embed ms (mean) | Retrieve ms p50 / p95 |", "|---|---|---|---|---|---|"]
    for r in ok:
        l = r["latency_ms"]
        L.append(f"| {r['model_id']} | {r['device']} | {r['model_load_s']:.2f} | {r['index_embed_s']:.3f} | {l['query_embed_mean']:.2f} | {l['retrieve_p50']:.2f} / {l['retrieve_p95']:.2f} |")
    L += ["", "Embedding is local compute: no per-token API charge is paid for either embedder. The ledger's 'embedding' line is a placeholder API-price assumption.", ""]
    if len(ok) == 2:
        a, b = ok; qa, qb = a["queries"], b["queries"]
        diff = [(x, y) for x, y in zip(qa, qb) if x["hybrid_top3"] != y["hybrid_top3"]]
        L += [f"## Where hybrid top-3 differs between {a['model_id']} and {b['model_id']} ({len(diff)} of {len(qa)} queries)", ""]
        for x, y in diff[:25]:
            L.append(f"- [{x['set']}] expect {x['expect']}: {x['q'][:70]!r} -> {a['kind']} {x['hybrid_top3']} vs {b['kind']} {y['hybrid_top3']}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument("--embedders", default="hash,sbert"); ap.add_argument("--split", default="test")
    ap.add_argument("--out", default=str(config.RESULTS / "retrieval_benchmark")); a = ap.parse_args(argv)
    cases = build_cases(a.split); ncases = {s: sum(1 for c in cases if c[0] == s) for s in ("conversations", "probes")}
    runs = [run_one(k.strip(), cases) for k in a.embedders.split(",")]
    md = render(runs, a.split, ncases); print(md)
    config.RESULTS.mkdir(exist_ok=True)
    open(a.out + ".md", "w", encoding="utf-8").write(md); open(a.out + ".json", "w", encoding="utf-8").write(json.dumps(runs, indent=1, ensure_ascii=False))
    return runs


if __name__ == "__main__":
    main()
