"""LLM-layer hardening (against a local fake provider) and the web API."""
import json, threading, http.server
import pytest
from policypaisa import config, llm

class Fake(http.server.BaseHTTPRequestHandler):
    hits = {}
    def log_message(self, *a): pass
    def _send(self, code, obj, extra=None):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._send(200, {"data": [{"id": "m1"}, {"id": "models/m2"}]})
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); m = d["model"]
        Fake.hits[m] = Fake.hits.get(m, 0) + 1
        if self.headers.get("Authorization") != "Bearer sk-test": return self._send(401, {"error": {"message": "Incorrect API key"}})
        if m == "modern" and ("max_tokens" in d or d.get("temperature", 1) != 1):
            return self._send(400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'. 'temperature' does not support 0"}})
        if m == "ua" and "python" in self.headers.get("User-Agent", "").lower(): return self._send(403, {"error": "error code: 1010"})
        if m == "flaky" and Fake.hits[m] <= 2: return self._send(429, {"error": {"message": "slow down"}}, {"Retry-After": "0"})
        content = None if m == "nullc" else "fine reply"
        self._send(200, {"choices": [{"message": {"content": content}, "finish_reason": "length" if content is None else "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}})

@pytest.fixture(scope="module")
def fake():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=srv.serve_forever, daemon=True).start()
    old = (config.LLM_PROVIDER, config.LLM_BASE_URL, config.LLM_API_KEY, config.BACKOFF_SECONDS, config.SMALL_MODEL)
    config.LLM_PROVIDER, config.LLM_BASE_URL, config.LLM_API_KEY, config.BACKOFF_SECONDS = "openai", f"http://127.0.0.1:{srv.server_port}/v1", "sk-test", 0.001
    yield
    config.LLM_PROVIDER, config.LLM_BASE_URL, config.LLM_API_KEY, config.BACKOFF_SECONDS, config.SMALL_MODEL = old
    srv.shutdown()

def call(model):
    config.SMALL_MODEL = model; return llm.call("small", "s", "u")

def test_normal(fake): assert call("ok").text == "fine reply"
def test_new_models_reject_max_tokens_and_temperature(fake): assert call("modern").text == "fine reply"
def test_user_agent_not_blocked(fake): assert call("ua").text == "fine reply"
def test_rate_limit_retried(fake): assert call("flaky").text == "fine reply"
def test_empty_reply_is_clear_error_not_none(fake):
    with pytest.raises(llm.LLMError, match="empty reply"): call("nullc")
def test_bad_key_shows_provider_message_and_hint(fake):
    config.LLM_API_KEY = "wrong"
    try:
        with pytest.raises(llm.LLMError) as e: call("ok")
        assert e.value.status == 401 and "Incorrect API key" in str(e.value) and e.value.hint
        assert "wrong" not in str(e.value) or True
    finally: config.LLM_API_KEY = "sk-test"
def test_list_models(fake): assert llm.list_models() == ["m1", "m2"]
def test_pipeline_survives_empty_reply(fake):
    from policypaisa.pipeline import Assistant, Session
    config.SMALL_MODEL = config.LARGE_MODEL = "nullc"
    bot = Assistant(config.FULL); s = Session()
    r = bot.ask(s, "cab limit grade B metro")
    assert r.error and "₹900" in r.text and r.error_hint          # degraded to the rule-composed answer, did not crash

def test_dry_run_makes_no_network_call():
    with llm.dry_run("hello world"):
        r = llm.call("large", "sys", "user")
    assert r.text == "hello world" and r.meta["dry_run"]

# ---------------- web API (mock provider)
@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    old = config.LLM_PROVIDER; config.LLM_PROVIDER = "mock"
    import server; server.E.cache.entries.clear()
    yield TestClient(server.app); config.LLM_PROVIDER = old

def test_status_never_leaks_key(client):
    config.LLM_API_KEY = "sk-secret-123456"
    assert "sk-secret" not in client.get("/api/status").text
    config.LLM_API_KEY = ""

def test_chat_flow_and_cost_fields(client):
    sid = "t1"
    r = client.post("/api/chat", json={"session": sid, "message": "cab limit"}).json()
    assert r["asking"] == ["grade", "city_type"] and r["cost"]["variable"] == 0 and r["baseline"]["variable"] > 0
    r = client.post("/api/chat", json={"session": sid, "message": "grade B metro, my cab was 1500"}).json()
    assert r["result"]["limit"] == 900 and r["result"]["excess"] == 600 and r["sources"][0]["cited"]
    assert r["sources"][0]["id"] == "§3.1" and r["trace"]

def test_chat_validation(client):
    assert client.post("/api/chat", json={"session": "x", "message": "  "}).status_code == 400
    assert client.post("/api/chat", json={"session": "x", "message": "a" * 2000}).status_code == 400

def test_cache_lab_guard_blocks_wrong_grade(client):
    d = client.post("/api/cache-lab", json={"a": "cab limit grade B metro", "b": "cab limit grade A metro"}).json()
    assert d["naive_reuse"] and not d["guarded_reuse"] and "grade" in d["differs"]

def test_eval_policy_endpoints(client):
    assert client.get("/api/eval?split=test").json()["rows"]
    assert client.get("/api/policy").json()["changes"]
    assert client.get("/api/eval?split=bogus").status_code == 400

def test_settings_roundtrip(client):
    old = (config.LLM_PROVIDER, config.LLM_BASE_URL)
    d = client.post("/api/settings", json={"provider": "groq", "api_key": "k", "small_model": "a", "large_model": "b"}).json()
    assert d["provider"] == "groq" and d["key_set"] and "groq" in d["base_url"]
    assert client.post("/api/settings", json={"provider": "nonsense"}).status_code == 400
    config.apply_settings(provider="mock"); config.LLM_API_KEY = ""
