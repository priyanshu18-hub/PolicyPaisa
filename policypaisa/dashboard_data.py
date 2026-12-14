"""Loaders shared by the Streamlit dashboard (app.py) and the web server. They read the files that
scripts/run_eval.py writes, so the numbers on screen are exactly the numbers in the report."""
import json, re
from pathlib import Path
import pandas as pd

def _read_split(base, pattern, split):
    p = Path(base) / pattern.format(split=split)
    return p if p.exists() else None

def load_evaluation(results_dir, split):
    p = _read_split(results_dir, "results_{split}.csv", split)
    return pd.read_csv(p) if p else pd.DataFrame()

def filter_evaluation(df, configs):
    if df.empty or not configs: return df
    return df[df["config"].isin(list(configs))].reset_index(drop=True)

def load_conversations(data_dir, split):
    p = _read_split(data_dir, "conversations_{split}.jsonl", split)
    if not p: return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

def conversation_turn_count(conversations):
    return sum(len(c.get("turns", [])) for c in conversations)

def _md_table(text, heading_re):
    """Return (header, rows) of the first markdown table after a heading that matches heading_re."""
    m = re.search(heading_re, text, re.I | re.M)
    if not m: return None, []
    rows = []
    for line in text[m.end():].splitlines():
        line = line.strip()
        if not line: 
            if rows: break
            continue
        if not line.startswith("|"):
            if rows: break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if set("".join(cells)) <= set("-: "): continue
        rows.append(cells)
    return (rows[0], rows[1:]) if rows else (None, [])

def load_report_cost_breakdown(results_dir, split):
    p = _read_split(results_dir, "report_{split}.md", split)
    if not p: return pd.DataFrame()
    head, rows = _md_table(p.read_text(encoding="utf-8"), r"^##\s*Cost breakdown.*$")
    if not head: return pd.DataFrame()
    head = ["category"] + ["optimised" if h.lower() in ("full", "optimised", "optimized") else h.lower() for h in head[1:]]
    df = pd.DataFrame(rows, columns=head)
    for c in head[1:]: df[c] = pd.to_numeric(df[c], errors="coerce")
    return df

def load_cache_safety(results_dir, split):
    p = _read_split(results_dir, "report_{split}.md", split)
    if not p: return pd.DataFrame()
    head, rows = _md_table(p.read_text(encoding="utf-8"), r"^##\s*Cache safety.*$")
    if not head: return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["cache", "wrong_reuses", "missed_reuses", "correct"])
    for c in ("wrong_reuses", "missed_reuses", "correct"): df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def check_eval_validity(rows):
    """Gate against incomplete/failed baseline runs so we never show misleading savings or deltas."""
    if not rows:
        return {"valid": False, "reason": "No evaluation rows found. Run scripts/run_eval.py to generate results."}
    base = next((r for r in rows if r.get("config") == "baseline"), None)
    if not base:
        return {"valid": False, "reason": "Baseline row missing. Re-run evaluation."}
    if int(base.get("llm_calls") or 0) == 0:
        return {"valid": False, "reason": "Baseline run incomplete (0 LLM calls). Re-run evaluation."}
    if float(base.get("answer_acc") or 0.0) == 0.0:
        return {"valid": False, "reason": "Baseline scored 0% accuracy (likely API/rate-limit failure). Re-run evaluation."}
    return {"valid": True, "reason": ""}


def compute_verdict(rows, cache_safety=None):
    """Compute plain-language verdict sentences from evaluation data."""
    gate = check_eval_validity(rows)
    if not gate["valid"]:
        return {
            "valid": False,
            "headline": gate["reason"],
            "cost_sentence": "Cost comparison withheld until baseline completes.",
            "acc_sentence": "Accuracy delta withheld until baseline completes.",
            "cache_sentence": _cache_verdict(cache_safety),
        }
    base = next(r for r in rows if r.get("config") == "baseline")
    opt = next((r for r in rows if r.get("config") in ("full", "optimised", "optimized")), rows[-1])
    save_var = float(opt.get("saving_var_pct") or 0.0)
    acc_opt = 100.0 * float(opt.get("answer_acc") or 0.0)
    acc_base = 100.0 * float(base.get("answer_acc") or 0.0)
    delta_pts = acc_opt - acc_base
    headline = f"{-save_var:+.1f}% variable cost at {acc_opt:.1f}% accuracy vs {acc_base:.1f}% baseline"
    cost_sentence = f"Variable cost changed by {-save_var:+.1f}% per conversation (baseline ${base['var_cost_per_conv']:.5f} vs optimised ${opt['var_cost_per_conv']:.5f})."
    acc_sentence = f"Accuracy held at {acc_opt:.1f}% ({delta_pts:+.1f} pts vs {acc_base:.1f}% baseline)."
    return {
        "valid": True,
        "headline": headline,
        "cost_sentence": cost_sentence,
        "acc_sentence": acc_sentence,
        "cache_sentence": _cache_verdict(cache_safety),
    }


def _cache_verdict(cache_safety):
    if not cache_safety:
        return "Cache safety not measured yet."
    guarded = next((c for c in cache_safety if "guard" in str(c.get("cache", "")).lower()), None)
    naive = next((c for c in cache_safety if "naive" in str(c.get("cache", "")).lower()), None)
    g_wrong = int(guarded.get("wrong_reuses", 0)) if guarded else 0
    n_wrong = int(naive.get("wrong_reuses", 0)) if naive else 0
    return f"Guarded cache had {g_wrong} wrong reuses vs {n_wrong} wrong reuses for similarity-only naive cache."


def simulate_rupees(baseline_usd, opt_usd, convs_per_month=10000, usd_to_inr=85.0):
    """Internally consistent monthly & yearly rupee simulator: saved = baseline - optimised."""
    b_m = float(baseline_usd) * float(convs_per_month) * float(usd_to_inr)
    o_m = float(opt_usd) * float(convs_per_month) * float(usd_to_inr)
    s_m = b_m - o_m
    return {
        "baseline_monthly_inr": round(b_m, 2),
        "optimised_monthly_inr": round(o_m, 2),
        "saved_monthly_inr": round(s_m, 2),
        "saved_yearly_inr": round(s_m * 12.0, 2),
    }


def load_scalability(results_dir):
    import json
    p = Path(results_dir) / "scalability.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
