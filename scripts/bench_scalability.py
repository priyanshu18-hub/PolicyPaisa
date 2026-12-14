"""Measure p50/p95 latency and cost per conversation at increasing query volumes."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from policypaisa import config, evalkit
from policypaisa.pipeline import Assistant, Session


def main():
    convs = evalkit.load("conversations_test.jsonl")
    volumes = [v for v in (5, 10, len(convs)) if v <= len(convs)] or [len(convs)]
    volumes = sorted(set(volumes))
    bot = Assistant(flags=config.Flags.full(), version="v2")
    results = []
    for vol in volumes:
        latencies = []
        total_var_cost = 0.0
        for conv in convs[:vol]:
            sess = Session()
            for turn in conv["turns"]:
                t0 = time.perf_counter()
                r = bot.ask(turn["q"], sess)
                latencies.append((time.perf_counter() - t0) * 1000.0)
                total_var_cost += getattr(r, "var_cost", 0.0)
        latencies.sort()
        n = len(latencies)
        p50 = latencies[n // 2] if n else 0.0
        p95 = latencies[min(n - 1, int(0.95 * n))] if n else 0.0
        results.append({
            "conversations": vol,
            "turns": n,
            "p50_ms": round(p50, 2),
            "p95_ms": round(p95, 2),
            "var_cost_per_conv": round(total_var_cost / max(1, vol), 6),
        })
    out = {
        "mode": "mock" if config.LLM_PROVIDER == "mock" else config.LLM_PROVIDER,
        "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "points": results,
    }
    out_path = config.RESULTS / "scalability.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Wrote {out_path} ({len(results)} volume points)")


if __name__ == "__main__":
    main()
