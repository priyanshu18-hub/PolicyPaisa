"""Per-query cost ledger covering every category the brief lists."""
from collections import defaultdict
from . import config
from .tokens import estimate_tokens

CATEGORIES = ["llm_input", "llm_output", "context_processing", "embedding", "vector_db",
              "retrieval", "rerank", "ingestion_share", "infra_share"]

class Ledger:
    def __init__(self):
        self.items = defaultdict(float)
        self.tokens = defaultdict(int)
        self.llm_calls = 0

    def add(self, category, usd):
        self.items[category] += usd

    def llm(self, tier, tokens_in, tokens_out, purpose="answer"):
        p = config.PRICES[tier]
        in_cat = "context_processing" if purpose == "context" else "llm_input"
        out_cat = "context_processing" if purpose == "context" else "llm_output"
        self.add(in_cat, tokens_in * p["in"] / 1e6)
        self.add(out_cat, tokens_out * p["out"] / 1e6)
        self.tokens["in_" + tier] += tokens_in
        self.tokens["out_" + tier] += tokens_out
        self.llm_calls += 1

    def embed(self, text):
        self.add("embedding", estimate_tokens(text) / 1000 * config.UNIT["embed_per_1k_tokens"])

    def vector_op(self, n=1):
        self.add("vector_db", n * config.UNIT["vector_op"])

    def retrieval(self):
        self.add("retrieval", config.UNIT["retrieval_per_query"])

    def rerank(self, pairs):
        self.add("rerank", pairs * config.UNIT["rerank_per_pair"])

    def shared(self):
        """Allocate ingestion and hosting evenly over the expected monthly query volume (same for every config)."""
        q = config.UNIT["expected_queries_per_month"]
        self.add("ingestion_share", config.UNIT["ingestion_one_time"] / q)
        self.add("infra_share", config.UNIT["infra_monthly"] / q)

    @property
    def total(self):
        return sum(self.items.values())

    def as_dict(self):
        d = {c: self.items.get(c, 0.0) for c in CATEGORIES}
        d["total"] = self.total
        d["variable"] = self.total - self.items.get("ingestion_share", 0) - self.items.get("infra_share", 0)
        return d
