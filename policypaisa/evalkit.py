"""Scoring, experiment runner and the cache safety test."""
import csv, json, statistics
from . import config
from .pipeline import Assistant, Session
from .cache import GuardedCache, NaiveSemanticCache
from .embeddings import get_embedder
from .state import ConvState
from .tokens import numbers_in

def load(name):
    return [json.loads(l) for l in (config.DATA / name).read_text(encoding="utf-8").splitlines() if l.strip()]

def score_turn(reply, exp):
    t = reply.lower()
    if exp["kind"] == "ask":
        return "?" in reply and any(k in t for k in [{"grade": "grade", "city_type": "metro"}[a] for a in exp["ask"]])
    ok = True
    if "numbers" in exp:
        ok &= all(float(n) in numbers_in(reply) for n in exp["numbers"])
    if "any" in exp:
        ok &= any(k in t for k in exp["any"])
    if exp.get("clause"):
        ok &= exp["clause"] in reply
    return ok

def run_set(flags, convs, version=None, on_progress=None):
    """Run every conversation with one shared assistant (so the cache can learn across conversations)."""
    bot = Assistant(flags, version=version)
    per_conv, hits, answers_ok, answers_n, asks_ok, asks_n, lat = [], 0, 0, 0, 0, 0, []
    var = tot = 0.0; calls = 0; tok = {"in_small": 0, "out_small": 0, "in_large": 0, "out_large": 0}; conv_ok = 0
    comp = {}
    total_convs = len(convs)
    for idx, c in enumerate(convs, 1):
        sess = Session(); cvar = ctot = 0.0; ok_all = True
        for turn in c["turns"]:
            r = bot.ask(sess, turn["user"])
            good = score_turn(r.text, turn["expect"])
            if turn["expect"]["kind"] == "answer": answers_n += 1; answers_ok += good
            else: asks_n += 1; asks_ok += good
            ok_all &= good; hits += r.cache_hit; calls += r.llm_calls; lat.append(r.latency)
            cvar += r.cost["variable"]; ctot += r.cost["total"]
            for k, v in r.cost.items():
                if k not in ("total", "variable"): comp[k] = comp.get(k, 0.0) + v
            for k in tok: tok[k] += r.tokens.get(k, 0)
        conv_ok += ok_all; per_conv.append((cvar, ctot)); var += cvar; tot += ctot
        if on_progress:
            on_progress(idx, total_convs, flags.label(), calls, bot.stats["errors"])
    n = len(convs)
    return {"config": flags.label(), "conversations": n, "turns": answers_n + asks_n,
            "cost_var_per_conv": var / n, "cost_total_per_conv": tot / n,
            "answer_acc": answers_ok / max(1, answers_n), "ask_acc": asks_ok / max(1, asks_n),
            "conv_success": conv_ok / n, "cache_hits": hits, "llm_calls": calls, "tokens": tok,
            "p50_latency_ms": 1000 * statistics.median(lat), "verify_fallbacks": bot.stats["verification_fallbacks"],
            "components": {k: v / n for k, v in comp.items()}}

def cache_safety(threshold=None):
    """For each pair, store question A then look up question B. Compare the guarded cache with a similarity-only cache."""
    emb = get_embedder(); th = config.CACHE_THRESHOLD if threshold is None else threshold
    res = {"guarded": {"wrong": 0, "missed": 0, "right": 0}, "naive": {"wrong": 0, "missed": 0, "right": 0}}
    detail = []
    for p in load("lookalike_pairs.jsonl"):
        va, vb = p.get("versions", [config.ACTIVE_VERSION] * 2)
        sa, sb = ConvState().update(p["a"]), ConvState().update(p["b"])
        ka = GuardedCache.make_key(sa.topic, sa.facts(), sa.amount, va); kb = GuardedCache.make_key(sb.topic, sb.facts(), sb.amount, vb)
        qa, qb = emb.embed(f"{sa.topic} {p['a']}"), emb.embed(f"{sb.topic} {p['b']}")
        g = GuardedCache(emb, th); g.store(ka, qa, "A"); g_hit = g.lookup(kb, qb)[0] is not None
        n = NaiveSemanticCache(th); n.store(emb.embed(p["a"]), "A"); n_hit = n.lookup(emb.embed(p["b"]))[0] is not None
        for name, hit in (("guarded", g_hit), ("naive", n_hit)):
            if hit and not p["reuse"]: res[name]["wrong"] += 1
            elif not hit and p["reuse"]: res[name]["missed"] += 1
            else: res[name]["right"] += 1
        detail.append((p["why"], p["reuse"], g_hit, n_hit))
    res["pairs"] = len(detail); res["detail"] = detail
    return res


def run_and_save(split, only=None, version="v2", emb=None, limit=None, on_progress=None):
    """Run ablations for `split`, write results/results_<split>.csv and results/report_<split>.md, and return summary."""
    config.RESULTS.mkdir(exist_ok=True)
    emb = emb or get_embedder()
    convs = load(f"conversations_{split}.jsonl")
    if limit and limit > 0:
        convs = convs[:limit]
    names = [n for n in config.ABLATIONS if not only or n in only]
    if not names:
        names = list(config.ABLATIONS)
    rows = [dict(name=n, **run_set(config.ABLATIONS[n], convs, version=version, on_progress=on_progress)) for n in names]
    base = rows[0]
    for r in rows:
        b_var = max(base["cost_var_per_conv"], 1e-12)
        b_tot = max(base["cost_total_per_conv"], 1e-12)
        r["save_var_pct"] = 100 * (base["cost_var_per_conv"] - r["cost_var_per_conv"]) / b_var
        r["save_tot_pct"] = 100 * (base["cost_total_per_conv"] - r["cost_total_per_conv"]) / b_tot
        r["acc_delta_pts"] = 100 * (r["answer_acc"] - base["answer_acc"])

    mock = config.LLM_PROVIDER == "mock"
    lines = [f"# Evaluation ({split} set: {base['conversations']} conversations, {base['turns']} turns)", ""]
    if mock:
        lines += [
            "> **WARNING: LLM_PROVIDER=mock. The mock is a plumbing simulator: token counts and cost mechanics are real, "
            "but ACCURACY NUMBERS ARE NOT MEANINGFUL. Set LLM_PROVIDER=openai with your own key for reportable results.**",
            "",
        ]
    else:
        lines += [
            f"**LLM provider:** {config.LLM_PROVIDER} · small=`{config.SMALL_MODEL}` · large=`{config.LARGE_MODEL}`.",
            "",
        ]
    lines += [
        f"**Embedding model:** {emb.label()} (requested: {emb.requested}). Embedding runs locally; the 'embedding' ledger line is a "
        f"placeholder API-price assumption, not a measured cost. Measured local embedding time this run: "
        f"{emb.stats['texts']} texts in {emb.stats['seconds']:.2f} s (documents + queries, all configurations).",
        "",
        "Cost per conversation in USD. 'Variable' = LLM + embeddings + vector DB + retrieval + rerank. "
        "'Fully loaded' also adds the ingestion and hosting share (see config.UNIT assumptions).",
        "",
        "| Config | Variable $/conv | Saving (variable) | Fully loaded $/conv | Saving (loaded) | Answer acc. | Acc. change (pts) | Conv. success | Cache hits | LLM calls | p50 ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['name']} | {r['cost_var_per_conv']:.5f} | {r['save_var_pct']:.1f}% | {r['cost_total_per_conv']:.5f} | {r['save_tot_pct']:.1f}% | "
            f"{100*r['answer_acc']:.1f}% | {r['acc_delta_pts']:+.1f} | {100*r['conv_success']:.0f}% | {r['cache_hits']} | {r['llm_calls']} | {r['p50_latency_ms']:.1f} |"
        )
    s = cache_safety()
    lines += ["", f"## Cache safety ({s['pairs']} look-alike pairs, threshold {config.CACHE_THRESHOLD})", "",
              "| Cache | Wrong reuses | Missed reuses | Correct |", "|---|---|---|---|"]
    for k in ("guarded", "naive"):
        lines.append(f"| {k} | {s[k]['wrong']} | {s[k]['missed']} | {s[k]['right']} |")
    f_row = rows[-1]
    lines += ["", f"## Cost breakdown per conversation (USD): {base['name']} vs {f_row['name']}", "", f"| Category | {base['name']} | {f_row['name']} |", "|---|---|---|"]
    for k in base["components"]:
        lines.append(f"| {k} | {base['components'][k]:.6f} | {f_row['components'].get(k, 0):.6f} |")
    lines += ["", "Data are synthetic and cache savings depend on the repeat rate in the conversations (see scripts/make_dataset.py)."]
    report = "\n".join(lines)
    (config.RESULTS / f"report_{split}.md").write_text(report, encoding="utf-8")
    with open(config.RESULTS / f"results_{split}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["config", "var_cost_per_conv", "saving_var_pct", "total_cost_per_conv", "saving_total_pct", "answer_acc", "acc_delta_pts", "conv_success", "cache_hits", "llm_calls"])
        for r in rows:
            w.writerow([r["name"], r["cost_var_per_conv"], r["save_var_pct"], r["cost_total_per_conv"], r["save_tot_pct"], r["answer_acc"], r["acc_delta_pts"], r["conv_success"], r["cache_hits"], r["llm_calls"]])
    return {"rows": rows, "report": report, "mock": mock}
