"""LLM access: an offline MOCK, any OpenAI-compatible HTTP API, and Anthropic's native API.

Hardened against the failures real providers produce:
  * newer models reject `max_tokens` / `temperature`  -> the call adapts (and remembers) instead of failing
  * CDN/WAF blocks on Python's default User-Agent      -> we send our own
  * 429 / 5xx / network errors                         -> bounded retries, honouring Retry-After
  * empty or malformed replies                         -> a clear LLMError, never a crash downstream
  * errors that hid the provider's explanation         -> LLMError carries status, provider message and a fix hint
The API key is never written to logs, errors or disk.

The MOCK is a *plumbing simulator*: it plays a competent reader of the supplied context so the whole pipeline,
cost accounting and cache can be tested offline. It must NOT be used to report accuracy. Use a real provider for that."""
import contextlib, json, os, random, re, threading, time, urllib.request, urllib.error
from . import config, rules, state
from .tokens import estimate_tokens

USER_AGENT = "PolicyPaisa/0.2 (+CODERED26 hackathon project)"
RETRYABLE = {408, 429, 500, 502, 503, 504, 529}
_STYLE = {}          # (base_url, model) -> learned request style, e.g. {"max": "max_completion_tokens", "temp": False}
_tls = threading.local()


class LLMError(Exception):
    """`status` is the HTTP status (None for network/parse errors). `hint` says what to fix. `retryable` drives backoff."""
    def __init__(self, message, status=None, hint=None, retryable=False, retry_after=None):
        super().__init__(message)
        self.status, self.hint, self.retryable, self.retry_after = status, hint, retryable, retry_after

    def to_dict(self):
        return {"message": str(self), "status": self.status, "hint": self.hint}


class Result:
    def __init__(self, text, tokens_in, tokens_out, meta=None):
        self.text, self.tokens_in, self.tokens_out, self.meta = text, tokens_in, tokens_out, meta or {}


@contextlib.contextmanager
def dry_run(assumed_answer):
    """Inside this block no network call is made: replies are the assumed answer and tokens are estimated from the
    prompt. Used to ESTIMATE what the baseline pipeline would have cost on a live provider without paying for it."""
    prev = getattr(_tls, "dry", None); _tls.dry = assumed_answer
    try: yield
    finally: _tls.dry = prev


# --------------------------------------------------------------------------- mock
def _mock(system, user, purpose):
    """Deterministic stand-in. Reads the same prompt a real model would see."""
    if purpose == "context":      # rewrite the user's last message as a standalone retrieval query
        st = state.ConvState(); st.awaiting = ["grade"]
        for line in re.findall(r"^USER: (.*)$", user, re.M): st.update(line)
        return " ".join(x for x in [rules.QUERY_HINT.get(st.topic, st.topic or ""), st.grade and f"grade {st.grade}", st.city_type] if x)
    m = re.search(r"VERIFIED_FACTS: (\{.*\})", user)
    if m:                         # pipeline gave rule-checked facts -> phrase them
        return rules.compose(json.loads(m.group(1)))
    # No verified facts: read history + excerpts like a real model would
    st = state.ConvState(); st.awaiting = ["grade"]
    ms = re.search(r"^STATE: topic=(\S+?); grade=(\S+?); city_type=(\S+?)(?:; amount=₹(\d+))?$", user, re.M)
    if ms:
        nz = lambda x: None if x == "None" else x
        st.topic, st.grade, st.city_type = nz(ms.group(1)), nz(ms.group(2)), nz(ms.group(3))
        st.amount = int(ms.group(4)) if ms.group(4) else None
    for line in re.findall(r"^USER: (.*)$", user, re.M): st.update(line)
    if st.topic is None:
        return "I can help with reimbursement questions. Which expense are you asking about?"
    miss = rules.missing_facts(st.topic, st.facts())
    if miss:
        ask = {"grade": "your employee grade (A, B or C)", "city_type": "whether the city is metro or non-metro"}
        return "To answer correctly, please tell me " + " and ".join(ask[k] for k in miss) + "?"
    r = rules.solve(st.topic, st.facts(), st.amount, config.ACTIVE_VERSION)
    excerpts = user.split("POLICY EXCERPTS:")[-1] if "POLICY EXCERPTS:" in user else ""
    if r["clause"] not in excerpts:
        return "I could not find that in the policy excerpts provided. Please contact HR."
    return rules.compose(r)


# --------------------------------------------------------------------------- HTTP plumbing
def _redact(text):
    k = config.LLM_API_KEY
    return text.replace(k, "***") if k and len(k) > 6 else text

def _provider_message(raw):
    """Pull the human-readable explanation out of an error body, whatever shape the provider used."""
    raw = raw or ""
    try:
        d = json.loads(raw)
        e = d.get("error", d) if isinstance(d, dict) else d
        if isinstance(e, dict): e = e.get("message") or e.get("detail") or e
        elif isinstance(d, dict) and not isinstance(e, str): e = d.get("message") or d.get("detail") or e
        if isinstance(e, list) and e and isinstance(e[0], dict): e = e[0].get("message", e)
        raw = e if isinstance(e, str) else json.dumps(e)
    except (ValueError, AttributeError):
        pass
    return _redact(re.sub(r"\s+", " ", str(raw)).strip())[:300]

def _hint(status, msg):
    m = (msg or "").lower()
    if status == 401: return "The API key was rejected. Re-copy it (no spaces or quotes) and check it belongs to this provider."
    if status == 403:
        if "1010" in m or "cloudflare" in m or "blocked" in m: return "The provider's firewall blocked the request. Try again, another network, or another provider."
        return "Access denied: the key may lack permission for this model, or your region/account is not allowed. Check billing and model access."
    if status == 404: return "Model or URL not found. Use 'List models' to pick a model your key can use, and check the base URL."
    if status == 400:
        if "auth key" in m or "api key" in m:
            return "The API key was rejected. Re-copy it using 'Copy key' (no spaces or quotes) or generate a new key in Google AI Studio."
        return "The provider rejected the request. See its message; often the model name is wrong or the model needs different settings."
    if status == 402: return "The account needs credit or billing enabled."
    if status == 429:
        if "quota" in m or "billing" in m or "credit" in m: return "Quota or credit exhausted. Add billing or choose a free-tier model."
        return "Rate limit hit. Wait a moment, send fewer requests, or pick another model."
    if status and status >= 500: return "The provider is having problems. Try again shortly."
    return None

def _post(url, headers, payload):
    """POST JSON. Returns (status, headers, text). Never raises for HTTP status; raises LLMError for network faults."""
    hdr = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT, **headers}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=hdr, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=config.REQUEST_TIMEOUT) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise LLMError(f"Could not reach {_redact(url.split('/chat')[0].split('/messages')[0].split('/models')[0])}: {_redact(str(reason))}",
                       hint="Check your internet connection, the base URL, and that a local server (e.g. Ollama) is running.", retryable=True)

def _get(url, headers):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT, **headers})
    try:
        with urllib.request.urlopen(req, timeout=config.REQUEST_TIMEOUT) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise LLMError(f"Could not reach the provider: {_redact(str(getattr(e, 'reason', e)))}", hint="Check your internet connection and the base URL.")

def _fail(status, headers, text):
    msg = _provider_message(text) or f"HTTP {status}"
    ra = None
    try: ra = float(headers.get("Retry-After")) if headers and headers.get("Retry-After") else None
    except (TypeError, ValueError): pass
    return LLMError(f"{status}: {msg}", status=status, hint=_hint(status, msg), retryable=status in RETRYABLE, retry_after=ra)

def _auth_headers(kind):
    k = config.LLM_API_KEY
    if kind == "anthropic":
        return {"x-api-key": k, "anthropic-version": "2023-06-01"}
    if kind == "gemini":
        return {"x-goog-api-key": k} if k else {}
    return {"Authorization": f"Bearer {k}"} if k else {}

def _text_of(content):
    if isinstance(content, str): return content
    if isinstance(content, list):   # some providers return a list of parts
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return ""

def _chat_openai(system, user, model, max_tokens):
    base = config.LLM_BASE_URL.rstrip("/"); key = (base, model)
    style = _STYLE.setdefault(key, {"max": "max_tokens", "temp": True})
    bumped = False
    for _ in range(4):               # a few request-shape adaptations; HTTP retries are handled by the caller
        payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        payload[style["max"]] = max_tokens if style["max"] == "max_tokens" and not bumped else max(max_tokens * 4, 1024)
        if style["temp"]: payload["temperature"] = 0
        status, hdrs, text = _post(base + "/chat/completions", _auth_headers("openai"), payload)
        if status == 400:
            msg = _provider_message(text).lower(); changed = False
            if "max_completion_tokens" in msg and style["max"] != "max_completion_tokens": style["max"] = "max_completion_tokens"; changed = True
            if "temperature" in msg and style["temp"]: style["temp"] = False; changed = True
            if changed: continue
        if status != 200: raise _fail(status, hdrs, text)
        try:
            d = json.loads(text); ch = d["choices"][0]; out = _text_of(ch.get("message", {}).get("content")).strip()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("The provider returned a reply in an unexpected format.", hint="Is the base URL an OpenAI-compatible /v1 endpoint?")
        u = d.get("usage") or {}
        if not out:
            if ch.get("finish_reason") == "length" and not bumped:   # reasoning models can spend the whole budget thinking
                bumped = True; style["max"] = style["max"]; continue
            raise LLMError(f"The model returned an empty reply (finish_reason={ch.get('finish_reason')}).",
                           hint="Pick a different model, or a non-reasoning model for this assistant.")
        return Result(out, u.get("prompt_tokens") or estimate_tokens(system + user), u.get("completion_tokens") or estimate_tokens(out),
                      {"finish": ch.get("finish_reason")})
    raise LLMError("The provider kept rejecting the request settings.", hint="Try another model.")

def _chat_anthropic(system, user, model, max_tokens):
    base = config.LLM_BASE_URL.rstrip("/"); key = (base, model)
    style = _STYLE.setdefault(key, {"max": "max_tokens", "temp": True})
    for _ in range(3):
        payload = {"model": model, "max_tokens": max(max_tokens, 64), "system": system, "messages": [{"role": "user", "content": user}]}
        if style["temp"]: payload["temperature"] = 0
        status, hdrs, text = _post(base + "/messages", _auth_headers("anthropic"), payload)
        if status == 400 and "temperature" in _provider_message(text).lower() and style["temp"]:
            style["temp"] = False; continue
        if status != 200: raise _fail(status, hdrs, text)
        try:
            d = json.loads(text); out = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text").strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise LLMError("The provider returned a reply in an unexpected format.", hint="Check the base URL (https://api.anthropic.com/v1).")
        if not out: raise LLMError("The model returned an empty reply.", hint="Try another model.")
        u = d.get("usage") or {}
        return Result(out, u.get("input_tokens") or estimate_tokens(system + user), u.get("output_tokens") or estimate_tokens(out))
    raise LLMError("The provider kept rejecting the request settings.", hint="Try another model.")

def _chat_gemini(system, user, model, max_tokens):
    base = config.LLM_BASE_URL.rstrip("/"); m = model.replace("models/", "", 1); key = (base, m)
    style = _STYLE.setdefault(key, {"temp": True})
    bumped = False
    for _ in range(3):
        gen_cfg = {"maxOutputTokens": max(max_tokens, 64) if not bumped else max(max_tokens * 4, 1024)}
        if style["temp"]: gen_cfg["temperature"] = 0
        payload = {"contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen_cfg}
        if system: payload["systemInstruction"] = {"parts": [{"text": system}]}
        status, hdrs, text = _post(f"{base}/models/{m}:generateContent", _auth_headers("gemini"), payload)
        if status == 400 and "temperature" in _provider_message(text).lower() and style["temp"]:
            style["temp"] = False; continue
        if status != 200: raise _fail(status, hdrs, text)
        try:
            d = json.loads(text); cand = d["candidates"][0]
            parts = cand.get("content", {}).get("parts", [])
            out = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought")).strip()
            if not out:
                out = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("The provider returned a reply in an unexpected format.", hint="Check the Gemini base URL (https://generativelanguage.googleapis.com/v1beta).")
        if not out:
            if cand.get("finishReason") == "MAX_TOKENS" and not bumped:
                bumped = True; continue
            raise LLMError(f"The model returned an empty reply (finishReason={cand.get('finishReason')}).", hint="Try another model.")
        u = d.get("usageMetadata") or {}
        return Result(out, u.get("promptTokenCount") or estimate_tokens(system + user),
                      u.get("candidatesTokenCount") or estimate_tokens(out), {"finish": cand.get("finishReason")})
    raise LLMError("The provider kept rejecting the request settings.", hint="Try another model.")

def _http(system, user, model, max_tokens):
    if not model or model.endswith("-model-name"):
        raise LLMError("No model is selected for this tier.", hint="Open Settings, choose a provider and pick models (use 'List models').")
    if config.PROVIDERS.get(config.LLM_PROVIDER, {"key": True})["key"] and not config.LLM_API_KEY:
        raise LLMError("No API key is set.", hint="Open Settings and paste your key (it stays in server memory only), or set LLM_API_KEY in .env.")
    kind = config.provider_kind()
    if kind == "anthropic": return _chat_anthropic(system, user, model, max_tokens)
    if kind == "gemini" and not config.LLM_BASE_URL.rstrip("/").endswith("/openai"):
        return _chat_gemini(system, user, model, max_tokens)
    return _chat_openai(system, user, model, max_tokens)


# --------------------------------------------------------------------------- public API
def call(tier, system, user, purpose="answer", max_tokens=300, _sleep=time.sleep, _fn=None):
    """Call the model for `tier` ('small' or 'large'). Retries retryable failures with backoff, then raises LLMError."""
    dry = getattr(_tls, "dry", None)
    if dry is not None:
        text = _mock(system, user, "context") if purpose == "context" else dry
        return Result(text, estimate_tokens(system + user), estimate_tokens(text), {"dry_run": True})
    model = config.SMALL_MODEL if tier == "small" else config.LARGE_MODEL
    if config.LLM_PROVIDER == "mock" and _fn is None:
        if random.random() < float(os.getenv("MOCK_ERROR_RATE", 0)):
            raise LLMError("simulated provider outage")
        text = _mock(system, user, purpose)
        return Result(text, estimate_tokens(system + user), estimate_tokens(text))
    fn = _fn or _http
    for attempt in range(config.MAX_RETRIES + 1):
        try:
            return fn(system, user, model, max_tokens)
        except urllib.error.HTTPError as e:               # raised by injected test functions
            err = LLMError(f"model API error {e.code}", status=e.code, retryable=e.code in RETRYABLE)
            err.retry_after = None
        except LLMError as e:
            err = e
        except (urllib.error.URLError, TimeoutError) as e:
            err = LLMError("model API unreachable", retryable=True)
        except Exception as e:                            # a bug or odd reply must never crash the chat
            raise LLMError(f"Unexpected error talking to the model: {_redact(str(e))[:200]}") from e
        if err.retryable and attempt < config.MAX_RETRIES:
            wait = min(err.retry_after, 10) if err.retry_after else config.BACKOFF_SECONDS * 2 ** attempt
            _sleep(wait); continue
        raise err
    raise LLMError("retries exhausted")


def list_models():
    """Models the configured key can use (for the Settings dropdowns)."""
    kind = config.provider_kind(); base = config.LLM_BASE_URL.rstrip("/")
    use_gemini_native = (kind == "gemini" and not base.endswith("/openai"))
    status, text = _get(base + "/models", _auth_headers("gemini" if use_gemini_native else kind))
    if status != 200: raise _fail(status, {}, text)
    try:
        d = json.loads(text)
        if use_gemini_native and "models" in d:
            ids = sorted({
                m["name"].replace("models/", "", 1)
                for m in d["models"]
                if not m.get("supportedGenerationMethods") or "generateContent" in m["supportedGenerationMethods"]
            })
        else:
            ids = sorted({m["id"].replace("models/", "", 1) for m in d["data"]})
    except (ValueError, KeyError, TypeError):
        raise LLMError("The provider's model list was in an unexpected format.", hint="Type the model name by hand.")
    return ids


def test_connection():
    """Send a tiny request through each tier and report exactly what happened."""
    out = {"provider": config.LLM_PROVIDER, "base_url": config.LLM_BASE_URL, "tiers": {}}
    if config.LLM_PROVIDER == "mock":
        out["ok"] = True; out["note"] = "Mock model selected: nothing to test. Pick a provider to use a real model."; return out
    ok = True
    for tier in ("small", "large"):
        t0 = time.perf_counter()
        try:
            r = call(tier, "You are a connectivity test.", "Reply with the single word: OK", max_tokens=20)
            out["tiers"][tier] = {"ok": True, "model": config.SMALL_MODEL if tier == "small" else config.LARGE_MODEL,
                                  "ms": round((time.perf_counter() - t0) * 1000), "reply": r.text[:60],
                                  "tokens_in": r.tokens_in, "tokens_out": r.tokens_out}
        except LLMError as e:
            ok = False
            out["tiers"][tier] = {"ok": False, "model": config.SMALL_MODEL if tier == "small" else config.LARGE_MODEL, **e.to_dict()}
    out["ok"] = ok
    return out
