import sys, urllib.error
sys.path.insert(0, ".")
import pytest
from policypaisa import config, rules, llm
from policypaisa.state import ConvState, parse_topic, parse_grade, parse_city_type, parse_amount
from policypaisa.policy_data import POLICY, render_markdown
from policypaisa.pipeline import Assistant, Session
from policypaisa.cache import GuardedCache, NaiveSemanticCache
from policypaisa.embeddings import HashEmbedder
from policypaisa.tokens import numbers_in

# ---- state parsing
def test_parsing():
    assert parse_topic("Can I claim a cab from the airport?") == "cab"
    assert parse_topic("What is the cab limit for Grade B? I paid ₹1100") == "cab"   # 'paid' must not mean payout
    assert parse_topic("When will I get my money back?") == "payout"
    assert parse_grade("I am in Grade b") == "B" and parse_grade("B", expecting=True) == "B" and parse_grade("B") is None
    assert parse_city_type("Bengaluru") == "metro" and parse_city_type("Mysuru") == "non-metro"
    assert parse_amount("I spent ₹1,100") == 1100 and parse_amount("paid 950 rupees") == 950

def test_topic_switch_resets_amount_but_keeps_grade():
    s = ConvState(); s.update("meal limit for grade A? I spent ₹850"); assert s.amount == 850
    s.update("and what about hotel?"); assert s.topic == "hotel" and s.amount is None and s.grade == "A"

# ---- rules agree with the policy text
def test_rules_numbers():
    r = rules.solve("cab", {"grade": "B", "city_type": "metro"}, 1100, "v2")
    assert (r["limit"], r["eligible"], r["excess"], r["clause"]) == (900, 900, 200, "§3.1")
    assert rules.solve("cab", {"grade": "B"}, None, "v2") is None          # missing city type

def test_policy_text_matches_rule_numbers():
    for v, p in POLICY.items():
        md = render_markdown(v)
        for tbl in (p["meals_per_day"], p["mobile_per_month"]):
            assert all(f"₹{x}" in md for x in tbl.values())
        for city in ("metro", "non-metro"):
            for key in ("cab_per_trip", "hotel_per_night"):
                assert all(f"₹{x}" in md for x in p[key][city].values())

# ---- guarded cache
def _cache_pair(a, b, va="v2", vb="v2", th=0.5):
    e = HashEmbedder(); sa, sb = ConvState().update(a), ConvState().update(b)
    g = GuardedCache(e, th); g.store(GuardedCache.make_key(sa.topic, sa.facts(), sa.amount, va), e.embed(a), "A")
    return g.lookup(GuardedCache.make_key(sb.topic, sb.facts(), sb.amount, vb), e.embed(b))[0] is not None

def test_cache_guard():
    base = "Meal limit for Grade A?"
    assert _cache_pair(base, "What is the meal limit for Grade A?")              # same facts -> reuse
    assert not _cache_pair(base, "Meal limit for Grade B?")                      # grade differs
    assert not _cache_pair("Cab limit Grade B in Mumbai?", "Cab limit Grade B in Mysuru?")   # city type differs
    assert not _cache_pair("Cab limit Grade B in Mumbai? I spent ₹1,100", "Cab limit Grade B in Mumbai? I spent ₹900")  # amount differs
    assert not _cache_pair(base, base, "v1", "v2")                               # policy version differs

def test_naive_cache_would_reuse_wrong_answer():
    e = HashEmbedder(); n = NaiveSemanticCache(0.8); n.store(e.embed("Meal limit for Grade A?"), "A")
    assert n.lookup(e.embed("Meal limit for Grade B?"))[0] is not None           # shows why the guard exists

# ---- pipeline behaviour
def test_clarify_costs_no_llm_call():
    bot = Assistant(config.FULL); r = bot.ask(Session(), "Can I claim a cab?")
    assert r.llm_calls == 0 and "grade" in r.text.lower() and r.cost["variable"] == 0

def test_cache_hit_second_time_and_version_change_invalidates():
    bot = Assistant(config.FULL); q = "What is the meal limit for Grade A?"
    r1 = bot.ask(Session(), q); r2 = bot.ask(Session(), q)
    assert not r1.cache_hit and r2.cache_hit and r2.llm_calls == 0 and r1.text == r2.text
    bot.set_version("v1"); r3 = bot.ask(Session(), q)
    assert not r3.cache_hit and "₹800" in r3.text                               # v1 meal limit for A

def test_verifier_replaces_wrong_numbers(monkeypatch):
    monkeypatch.setattr(llm, "call", lambda *a, **k: llm.Result("The limit is ₹5,000 per day. (Source: Policy v2 §2.1)", 10, 10))
    bot = Assistant(config.FULL); r = bot.ask(Session(), "Meal limit for Grade A?")
    assert r.verification_fallback and "₹900" in r.text and "5,000" not in r.text

def test_api_failure_degrades_gracefully(monkeypatch):
    def boom(*a, **k): raise llm.LLMError("down")
    monkeypatch.setattr(llm, "call", boom)
    bot = Assistant(config.FULL); r = bot.ask(Session(), "Meal limit for Grade A?")
    assert r.error and "₹900" in r.text                                          # rule engine still answers
    b2 = Assistant(config.BASELINE); r2 = b2.ask(Session(), "Meal limit for Grade A?")
    assert r2.error and "contact HR" in r2.text                                  # clear failure state

# ---- LLM retries
def _http_err(code): return urllib.error.HTTPError("u", code, "m", {}, None)

def test_retry_then_success(monkeypatch):
    calls = {"n": 0}
    def flaky(system, user, model, mt):
        calls["n"] += 1
        if calls["n"] < 3: raise _http_err(429)
        return llm.Result("ok", 1, 1)
    sleeps = []
    assert llm.call("small", "s", "u", _fn=flaky, _sleep=sleeps.append).text == "ok"
    assert calls["n"] == 3 and sleeps == [1.0, 2.0]                              # exponential backoff

def test_retries_are_bounded(monkeypatch):
    def always(*a): raise _http_err(503)
    with pytest.raises(llm.LLMError):
        llm.call("small", "s", "u", _fn=always, _sleep=lambda s: None)

def test_verifier_number_extraction_ignores_clause_and_version():
    assert numbers_in("Limit ₹1,100 (Source: Policy v2 §3.1)") == {1100.0}

def test_multi_claim_pairs_each_amount_to_its_topic(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "mock")
    bot = Assistant(config.FULL)
    q = "I am Grade B in a metro city. Check my reimbursement for meals ₹800, cab ₹1100, hotel ₹4500, and mobile ₹1200."
    r = bot.ask(Session(), q)
    assert r.result and r.result["totals"] == {"claimed": 7600, "eligible": 6600, "excess": 1000}
    by_topic = {it["topic"]: it for it in r.result["items"]}
    assert by_topic["meals"]["eligible"] == 700 and by_topic["cab"]["eligible"] == 900
    assert by_topic["hotel"]["eligible"] == 4000 and by_topic["mobile"]["eligible"] == 1000
    assert "6,600" in r.text and "1,000" in r.text

def test_hr_store_approvals_and_policy_v3(monkeypatch, tmp_path):
    from policypaisa import hr_store
    monkeypatch.setattr(hr_store, "_PATH", tmp_path / "hr_state.json")
    rec = hr_store.submit_claim("Test User", "B", "metro", "Hotel ₹12,000", 12000, 4000, 8000, "Client visit", "v2", employee_email="test@company.com")
    assert rec["needs_dept_head"] and rec["status"] == "pending"
    done, mail = hr_store.decide_claim(rec["id"], "approved", "OK")
    assert done["status"] == "approved" and done["hr_note"] == "OK" and mail["to"] == ["test@company.com"]
    undone, pr, undo_mail = hr_store.undo_mistake_claim(rec["id"], "Approved by mistake")
    assert undone["status"] == "pending" and pr["status"] == "merged" and undo_mail["to"] == ["test@company.com"]
    pol_pr = hr_store.create_policy_pr({"meals_per_day": {"A": 950, "B": 750, "C": 550}}, "Q4 meal update")
    merged_pol, pol_mail = hr_store.merge_pr(pol_pr["id"], reviewer="hr")
    assert merged_pol["status"] == "merged" and "v3" in POLICY and POLICY["v3"]["meals_per_day"]["B"] == 750 and pol_mail["subject"]
    hr_store.reset_policy_v3(notify=False)
    assert "v3" not in POLICY
