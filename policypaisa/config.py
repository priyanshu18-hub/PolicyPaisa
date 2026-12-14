"""Central configuration. Everything that is an ASSUMPTION is labelled so it can be replaced."""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def _load_dotenv(path):
    """Read KEY=VALUE lines from .env (never overrides variables that are already set)."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass
_load_dotenv(ROOT / ".env")
DATA = ROOT / "data"
RESULTS = ROOT / "results"
ACTIVE_VERSION = os.getenv("POLICY_VERSION", "v2")   # the policy version currently in force

# ---- LLM provider (set via environment / .env, or at runtime from the web UI) --------------------
# Presets. "kind" is the wire format: "openai" = OpenAI-compatible /chat/completions, "anthropic" = native /messages.
PROVIDERS = {
    "openai":     {"label": "OpenAI",                 "kind": "openai",    "base_url": "https://api.openai.com/v1", "key": True},
    "gemini":     {"label": "Google Gemini",          "kind": "gemini",    "base_url": "https://generativelanguage.googleapis.com/v1beta", "key": True},
    "groq":       {"label": "Groq",                   "kind": "openai",    "base_url": "https://api.groq.com/openai/v1", "key": True},
    "openrouter": {"label": "OpenRouter",             "kind": "openai",    "base_url": "https://openrouter.ai/api/v1", "key": True},
    "anthropic":  {"label": "Anthropic",              "kind": "anthropic", "base_url": "https://api.anthropic.com/v1", "key": True},
    "ollama":     {"label": "Ollama (local, free)",   "kind": "openai",    "base_url": "http://localhost:11434/v1", "key": False},
    "custom":     {"label": "Custom (OpenAI-compatible)", "kind": "openai", "base_url": "", "key": True},
}
_GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
_RAW_PROVIDER = os.getenv("LLM_PROVIDER", "").strip()
LLM_PROVIDER = _RAW_PROVIDER or ("gemini" if _GEMINI_API_KEY else "mock")   # "mock" (offline) or a key of PROVIDERS
LLM_BASE_URL = os.getenv("LLM_BASE_URL") or PROVIDERS.get(LLM_PROVIDER, PROVIDERS["openai"])["base_url"]
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip() or _GEMINI_API_KEY       # keep out of git; read only on server
SMALL_MODEL = os.getenv("SMALL_MODEL") or ("gemini-3.5-flash-lite" if LLM_PROVIDER == "gemini" else "small-model-name")
LARGE_MODEL = os.getenv("LARGE_MODEL") or ("gemini-3.5-flash-lite" if LLM_PROVIDER == "gemini" else "large-model-name")
MAX_RETRIES = 3                                       # bounded retries for HTTP 429/5xx and network errors
BACKOFF_SECONDS = 1.0
REQUEST_TIMEOUT = float(os.getenv("LLM_TIMEOUT", 60))

def provider_kind():
    return PROVIDERS.get(LLM_PROVIDER, {"kind": "openai"})["kind"]

USD_TO_INR = float(os.getenv("USD_TO_INR", 85.0))

# ---- Admin & HR Portal authentication + optional SMTP email notifications
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "policypaisa-admin")
HR_USER = os.getenv("HR_USER", "hr")
HR_PASSWORD = os.getenv("HR_PASSWORD", "policypaisa-hr")
EMP_USER = os.getenv("EMP_USER", "employee")
EMP_PASSWORD = os.getenv("EMP_PASSWORD", "policypaisa-emp")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
HR_NOTIFY_EMAILS = os.getenv("HR_NOTIFY_EMAILS", "d0378369@gmail.com")
# HTTPS email transports (work on Render free tier / hosts that block outbound SMTP ports 25/465/587)
EMAIL_WEBHOOK_URL = os.getenv("EMAIL_WEBHOOK_URL", "").strip()
EMAIL_WEBHOOK_SECRET = os.getenv("EMAIL_WEBHOOK_SECRET", "").strip()
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()


def _persist_env(updates):
    """Update or append KEY=VALUE pairs in ROOT / '.env'."""
    env_path = ROOT / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    remaining = dict(updates)
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}={remaining.pop(k)}")
                continue
        new_lines.append(line)
    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def apply_email_settings(
    host=None,
    port=None,
    user=None,
    password=None,
    sender=None,
    notify_emails=None,
    webhook_url=None,
    webhook_secret=None,
    brevo_api_key=None,
    resend_api_key=None,
):
    """Update email notification settings in server memory and persist them to .env."""
    global SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM, HR_NOTIFY_EMAILS
    global EMAIL_WEBHOOK_URL, EMAIL_WEBHOOK_SECRET, BREVO_API_KEY, RESEND_API_KEY
    if host is not None: SMTP_HOST = host.strip()
    if port is not None and int(port) > 0: SMTP_PORT = int(port)
    if user is not None: SMTP_USER = user.strip()
    if password is not None and password != "": SMTP_PASS = password
    if sender is not None: SMTP_FROM = sender.strip()
    if notify_emails is not None: HR_NOTIFY_EMAILS = notify_emails.strip()
    if webhook_url is not None: EMAIL_WEBHOOK_URL = webhook_url.strip()
    if webhook_secret is not None and webhook_secret != "": EMAIL_WEBHOOK_SECRET = webhook_secret.strip()
    if brevo_api_key is not None and brevo_api_key != "": BREVO_API_KEY = brevo_api_key.strip()
    if resend_api_key is not None and resend_api_key != "": RESEND_API_KEY = resend_api_key.strip()
    updates = {
        "SMTP_HOST": SMTP_HOST,
        "SMTP_PORT": str(SMTP_PORT),
        "SMTP_USER": SMTP_USER,
        "SMTP_PASS": SMTP_PASS,
        "SMTP_FROM": SMTP_FROM,
        "HR_NOTIFY_EMAILS": HR_NOTIFY_EMAILS,
        "EMAIL_WEBHOOK_URL": EMAIL_WEBHOOK_URL,
    }
    if EMAIL_WEBHOOK_SECRET: updates["EMAIL_WEBHOOK_SECRET"] = EMAIL_WEBHOOK_SECRET
    if BREVO_API_KEY: updates["BREVO_API_KEY"] = BREVO_API_KEY
    if RESEND_API_KEY: updates["RESEND_API_KEY"] = RESEND_API_KEY
    _persist_env(updates)

def apply_settings(provider=None, base_url=None, api_key=None, small=None, large=None, prices=None, usd_to_inr=None):
    """Change the LLM settings at runtime (used by the web UI). The key lives in this process's memory only."""
    global LLM_PROVIDER, LLM_BASE_URL, LLM_API_KEY, SMALL_MODEL, LARGE_MODEL, USD_TO_INR
    if provider is not None:
        LLM_PROVIDER = provider
        if provider in PROVIDERS and base_url is None:
            LLM_BASE_URL = PROVIDERS[provider]["base_url"] or LLM_BASE_URL
    if base_url: LLM_BASE_URL = base_url.strip()
    if api_key is not None and api_key != "": LLM_API_KEY = api_key.strip()
    if small: SMALL_MODEL = small.strip()
    if large: LARGE_MODEL = large.strip()
    if usd_to_inr is not None and float(usd_to_inr) > 0: USD_TO_INR = float(usd_to_inr)
    for tier, d in (prices or {}).items():
        if tier in PRICES:
            for k in ("in", "out"):
                if d.get(k) is not None: PRICES[tier][k] = float(d[k])

# ---- Price table: USD per 1M tokens. PLACEHOLDERS: replace with your provider's current prices.
PRICES = {
    "small": {"in": float(os.getenv("SMALL_PRICE_IN", 0.15)), "out": float(os.getenv("SMALL_PRICE_OUT", 0.60))},
    "large": {"in": float(os.getenv("LARGE_PRICE_IN", 2.50)), "out": float(os.getenv("LARGE_PRICE_OUT", 10.00))},
}

# ---- Unit costs for non-LLM stages (USD). ASSUMPTIONS for a small cloud deployment; edit to match yours.
UNIT = {
    # ASSUMPTION, not a measurement. It is a placeholder for a hosted embedding API price. Local embedders (hash, SBERT)
    # pay NO per-token API fee; their real cost is local compute, measured separately as wall-clock seconds
    # (embedder.stats / the "Embedding" line of the eval report). Replace with your provider's price if you use a paid API.
    "embed_per_1k_tokens": 0.00002,
    "vector_op": 0.0000005,            # one vector-store read or write
    "retrieval_per_query": 0.000002,   # keyword/BM25 compute
    "rerank_per_pair": 0.000001,       # one (query, passage) rerank score
    "infra_monthly": 20.0,             # app + vector DB hosting per month
    "ingestion_one_time": 0.05,        # embedding the policy documents once
    "expected_queries_per_month": 10000,
}

# ---- Retrieval / cache settings
BASELINE_TOP_K = 10      # basic stack: send the top 10 chunks
OPTIMISED_TOP_K = 3      # trimmed context
CACHE_THRESHOLD = float(os.getenv("CACHE_THRESHOLD", 0.70))   # tune on the DEV set (scripts/run_eval.py --tune)
CANDIDATES = 10          # candidates passed to the reranker

@dataclass(frozen=True)
class Flags:
    """One flag per optimisation, so each can be measured on its own (ablation)."""
    state: bool = False      # state tracker: compact history, rule-based rewrite, clarify without an LLM call
    trim: bool = False       # hybrid retrieval + version filter + only the best clauses
    cache: bool = False      # guarded semantic cache
    routing: bool = False    # small model for routine questions, large model only for hard ones
    rules: bool = False      # rule engine computes numbers; verification step checks the reply

    def label(self) -> str:
        on = [k for k, v in self.__dict__.items() if v]
        return "baseline" if not on else "+".join(on)

BASELINE = Flags()
FULL = Flags(state=True, trim=True, cache=True, routing=True, rules=True)
ABLATIONS = {
    "baseline": BASELINE,
    "+state": Flags(state=True),
    "+trim": Flags(trim=True),
    "+cache": Flags(cache=True),
    "+routing": Flags(routing=True),
    "+rules": Flags(rules=True),
    "full": FULL,
}
