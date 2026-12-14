"""PolicyPaisa web server.   Run:  uvicorn server:app --port 8000      then open http://localhost:8000

JSON API behind the single-page UI in web/. The API key you paste in Settings lives in this process's memory only:
it is never returned to the browser, logged, or written to disk."""
import hmac, json, secrets, threading, time, uuid
from pathlib import Path
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from typing import Optional

from policypaisa import config, llm, rules, dashboard_data as dd, evalkit, hr_store, notifier, policy_pdf
from policypaisa.config import Flags
from policypaisa.cache import GuardedCache, NaiveSemanticCache
from policypaisa.embeddings import get_embedder
from policypaisa.pipeline import Assistant, Session
from policypaisa.policy_data import clauses, POLICY
from policypaisa.state import ConvState
from policypaisa.tokens import estimate_tokens

hr_store.sync_policy_from_disk()

WEB = Path(__file__).parent / "web"
app = FastAPI(title="PolicyPaisa", version="0.2")

FLAG_KEYS = ("state", "trim", "cache", "routing", "rules")
TOPIC_CHIPS = {"meals": "Meal limit", "cab": "Cab limit", "hotel": "Hotel limit", "mobile": "Mobile bill",
               "air": "Flight rules", "deadline": "Claim deadline", "receipt": "Receipts", "approval": "Approvals",
               "payout": "Payout time", "not_reimbursable": "What's not covered"}
FOLLOWUPS = {
    "meals": ["How much is the cab limit?", "Do I need a receipt?"],
    "cab": ["What about hotel limits?", "Do I need a receipt?", "Is my ₹2,000 cab ride covered?"],
    "hotel": ["Is my ₹5,000 hotel stay covered?", "What about meals?"],
    "mobile": ["What is the claim deadline?", "Who approves my claim?"],
    "air": ["Can I take business class?", "What is the claim deadline?"],
    "deadline": ["When will I get paid?", "Do I need a receipt?"],
    "receipt": ["Who approves claims?", "What is the claim deadline?"],
    "approval": ["When will I get paid?"],
    "payout": ["What is the claim deadline?"],
    "not_reimbursable": ["What is the meal limit?"],
}


class Engine:
    """One shared embedder and cache, memoised assistants per (flags, version), one Session per browser tab."""
    def __init__(self):
        self.lock = threading.RLock()
        self.embedder = get_embedder()
        self.cache = GuardedCache(self.embedder)
        self.bots, self.sessions, self.feedback, self.hr_tokens, self.admin_tokens, self.emp_tokens = {}, {}, [], {}, {}, {}

    def bot(self, flags, version):
        key = (tuple(getattr(flags, k) for k in FLAG_KEYS), version)
        with self.lock:
            if key not in self.bots:
                self.bots[key] = Assistant(flags, version=version, cache=self.cache if flags.cache else None, embedder=self.embedder)
            return self.bots[key]

    def session(self, sid):
        with self.lock:
            if sid not in self.sessions:
                self.sessions[sid] = {"opt": Session(), "base": Session(), "lock": threading.Lock(), "turns": [],
                                      "created": time.time(), "totals": {"opt": 0.0, "base": 0.0}}
            return self.sessions[sid]

    def reset_policy_cache(self, version="v3"):
        with self.lock:
            for k in [k for k in self.bots if k[1] == version]:
                self.bots.pop(k, None)
            self.cache.entries.clear()


E = Engine()


def flags_from(d):
    d = d or {}
    return Flags(**{k: bool(d.get(k, True)) for k in FLAG_KEYS})


def pack_sources(bot, ids, cited=None):
    """Clauses that informed the answer. Clauses the rule engine actually used are marked `cited` and listed first."""
    ids = list(ids or [])
    cited_list = list(cited) if isinstance(cited, (list, tuple, set)) else ([cited] if cited else [])
    cited_set = set(cited_list)
    for c in reversed(cited_list):
        if c in ids: ids.remove(c); ids.insert(0, c)
    out = []
    for cid in ids:
        doc = bot.index.store.docs.get(cid)
        if doc: out.append({"id": cid, "title": doc.get("title", ""), "text": doc["text"], "cited": cid in cited_set})
    return out


def quick_replies(reply):
    a = reply.asking
    if "topic" in a: return [{"label": v, "send": v} for k, v in list(TOPIC_CHIPS.items())[:6]]
    q = []
    if "grade" in a: q += [{"label": f"Grade {g}", "send": f"Grade {g}"} for g in "ABC"]
    if "city_type" in a: q += [{"label": "Metro", "send": "Metro city"}, {"label": "Non-metro", "send": "Non-metro city"}]
    if q: return q
    return [{"label": t, "send": t} for t in FOLLOWUPS.get(reply.topic, [])]


# ------------------------------------------------------------------ models
class ChatIn(BaseModel):
    session: str
    message: str
    flags: Optional[dict] = None
    version: Optional[str] = None

class SettingsIn(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    small_model: Optional[str] = None
    large_model: Optional[str] = None
    prices: Optional[dict] = None
    usd_to_inr: Optional[float] = None

class CalcIn(BaseModel):
    grade: str = "B"
    city_type: str = "metro"
    version: Optional[str] = None
    meals: int = 0
    cab: int = 0
    hotel: int = 0
    mobile: int = 0

class ClaimIn(BaseModel):
    employee: str = "Employee"
    employee_email: Optional[str] = ""
    grade: str = "B"
    city_type: str = "metro"
    version: Optional[str] = None
    summary: str
    claimed: int
    eligible: int = 0
    excess: int = 0
    note: Optional[str] = ""

class DecisionIn(BaseModel):
    status: str
    hr_note: Optional[str] = ""

class LoginIn(BaseModel):
    username: str
    password: str

class EmployeeLoginIn(BaseModel):
    username: str
    password: str
    name: Optional[str] = ""
    email: Optional[str] = ""

class ClaimPRIn(BaseModel):
    claim_id: str
    to_status: str = "pending"
    reason: str = ""
    requested_by: Optional[str] = "HR"

class PolicyPRIn(BaseModel):
    patch: dict
    reason: str = ""
    requested_by: Optional[str] = "HR"

class PRReviewIn(BaseModel):
    note: Optional[str] = ""

class EmailSettingsIn(BaseModel):
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    password: Optional[str] = None
    sender: Optional[str] = None
    notify_emails: Optional[str] = None
    webhook_url: Optional[str] = None
    webhook_secret: Optional[str] = None
    brevo_api_key: Optional[str] = None
    resend_api_key: Optional[str] = None
    test_to: Optional[str] = None

class FeedbackIn(BaseModel):
    session: str
    turn: int
    rating: str
    note: Optional[str] = ""

class CacheLabIn(BaseModel):
    a: str
    b: str
    version_a: Optional[str] = None
    version_b: Optional[str] = None
    threshold: Optional[float] = None


# ------------------------------------------------------------------ status / settings
def status():
    return {
        "provider": config.LLM_PROVIDER, "provider_label": config.PROVIDERS.get(config.LLM_PROVIDER, {}).get("label", "Mock (offline)"),
        "base_url": config.LLM_BASE_URL, "key_set": bool(config.LLM_API_KEY), "mock": config.LLM_PROVIDER == "mock",
        "small_model": config.SMALL_MODEL, "large_model": config.LARGE_MODEL, "prices": config.PRICES,
        "usd_to_inr": config.USD_TO_INR,
        "providers": {k: {"label": v["label"], "base_url": v["base_url"], "needs_key": v["key"], "kind": v["kind"]} for k, v in config.PROVIDERS.items()},
        "embedder": E.embedder.describe(), "versions": sorted(POLICY), "active_version": config.ACTIVE_VERSION,
        "cache_threshold": config.CACHE_THRESHOLD, "cache_entries": len(E.cache.entries),
        "top_k": {"baseline": config.BASELINE_TOP_K, "optimised": config.OPTIMISED_TOP_K},
    }

def _valid_token(bag, token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    with E.lock:
        info = bag.get(token)
        if not info:
            return None
        if info["exp"] < time.time():
            bag.pop(token, None)
            return None
        return info["user"]


def require_hr(x_hr_token: Optional[str] = Header(default=None)):
    user = _valid_token(E.hr_tokens, x_hr_token)
    if not user:
        raise HTTPException(401, "HR login required. Please sign in to HR Portal.")
    return user


def require_admin(x_admin_token: Optional[str] = Header(default=None)):
    user = _valid_token(E.admin_tokens, x_admin_token)
    if not user:
        raise HTTPException(401, "Admin login required to access Settings.")
    return user


@app.get("/api/admin/auth")
def api_admin_auth(x_admin_token: Optional[str] = Header(default=None)):
    user = _valid_token(E.admin_tokens, x_admin_token)
    return {"authenticated": bool(user), "user": user, "hint_user": config.ADMIN_USER}


@app.post("/api/admin/login")
def api_admin_login(body: LoginIn):
    u_ok = hmac.compare_digest(body.username.strip(), config.ADMIN_USER)
    p_ok = hmac.compare_digest(body.password, config.ADMIN_PASSWORD)
    if not (u_ok and p_ok):
        raise HTTPException(401, "Invalid Admin username or password.")
    tok = secrets.token_urlsafe(32)
    with E.lock:
        E.admin_tokens[tok] = {"user": config.ADMIN_USER, "exp": time.time() + 12 * 3600}
    return {"token": tok, "user": config.ADMIN_USER, "status": status()}


@app.post("/api/admin/logout")
def api_admin_logout(x_admin_token: Optional[str] = Header(default=None)):
    if x_admin_token:
        with E.lock:
            E.admin_tokens.pop(x_admin_token, None)
    return {"ok": True}


@app.get("/api/employee/auth")
def api_employee_auth(x_employee_token: Optional[str] = Header(default=None)):
    if x_employee_token:
        with E.lock:
            info = E.emp_tokens.get(x_employee_token)
            if info and info["exp"] >= time.time():
                return {
                    "authenticated": True,
                    "user": info["user"],
                    "role": info["role"],
                    "name": info["name"],
                    "email": info["email"],
                    "hint_user": config.EMP_USER,
                }
            if info:
                E.emp_tokens.pop(x_employee_token, None)
    return {"authenticated": False, "user": None, "role": None, "name": "", "email": "", "hint_user": config.EMP_USER}


@app.post("/api/employee/login")
def api_employee_login(body: EmployeeLoginIn):
    uname = body.username.strip()
    u_ok = hmac.compare_digest(uname, config.EMP_USER) or ("@" in uname and len(uname) >= 5)
    p_ok = hmac.compare_digest(body.password, config.EMP_PASSWORD)
    if not (u_ok and p_ok):
        raise HTTPException(401, "Invalid employee username/email or password.")
    tok = secrets.token_urlsafe(32)
    name = (body.name or "").strip()[:80] or (uname.split("@")[0].replace(".", " ").title() if "@" in uname else "Employee")
    email = (body.email or "").strip()[:120] or (uname if "@" in uname else "")
    with E.lock:
        E.emp_tokens[tok] = {"user": uname, "role": "employee", "name": name, "email": email, "exp": time.time() + 12 * 3600}
    return {"token": tok, "user": uname, "role": "employee", "name": name, "email": email}


@app.post("/api/employee/guest")
def api_employee_guest():
    tok = secrets.token_urlsafe(32)
    with E.lock:
        E.emp_tokens[tok] = {
            "user": "guest",
            "role": "guest",
            "name": "Guest Judge",
            "email": "guest.judge@policypaisa.demo",
            "exp": time.time() + 12 * 3600,
        }
    return {"token": tok, "user": "guest", "role": "guest", "name": "Guest Judge", "email": "guest.judge@policypaisa.demo"}


@app.post("/api/employee/logout")
def api_employee_logout(x_employee_token: Optional[str] = Header(default=None)):
    if x_employee_token:
        with E.lock:
            E.emp_tokens.pop(x_employee_token, None)
    return {"ok": True}


@app.get("/api/status")
def api_status(): return status()

@app.post("/api/settings")
def api_settings(s: SettingsIn, _admin: str = Depends(require_admin)):
    if s.provider and s.provider != "mock" and s.provider not in config.PROVIDERS:
        raise HTTPException(400, f"Unknown provider '{s.provider}'.")
    config.apply_settings(provider=s.provider, base_url=s.base_url or None, api_key=s.api_key,
                          small=s.small_model, large=s.large_model, prices=s.prices, usd_to_inr=s.usd_to_inr)
    with E.lock:
        E.cache.entries.clear()          # answers produced by another model/price setup must not be reused
    return status()

@app.post("/api/test-connection")
def api_test(_admin: str = Depends(require_admin)): return llm.test_connection()

@app.get("/api/models")
def api_models(_admin: str = Depends(require_admin)):
    if config.LLM_PROVIDER == "mock": return {"models": [], "note": "Mock model selected."}
    try: return {"models": llm.list_models()}
    except llm.LLMError as e: return JSONResponse({"models": [], "error": e.to_dict()}, status_code=200)


# ------------------------------------------------------------------ chat
@app.post("/api/chat")
def api_chat(c: ChatIn):
    msg = c.message.strip()
    if not msg: raise HTTPException(400, "Empty message.")
    if len(msg) > 1500: raise HTTPException(400, "Message too long (limit 1,500 characters).")
    version = c.version if c.version in POLICY else config.ACTIVE_VERSION
    flags = flags_from(c.flags)
    S = E.session(c.session)
    with S["lock"]:
        bot = E.bot(flags, version)
        base_bot = E.bot(config.BASELINE, version)
        reply = bot.ask(S["opt"], msg)
        # Baseline ESTIMATE: run the basic RAG stack on the same conversation in dry-run (no network, no spend),
        # assuming it would have produced the same answer text. Cost is computed from real prompt sizes.
        with llm.dry_run(reply.text):
            b = base_bot.ask(S["base"], msg)
        S["totals"]["opt"] += reply.cost["variable"]; S["totals"]["base"] += b.cost["variable"]
        idx = len(S["turns"])
        turn = {
            "turn": idx, "user": msg, "text": reply.text, "route": reply.route, "tier": reply.tier, "cache_hit": reply.cache_hit,
            "sources": pack_sources(bot, reply.sources, (reply.result or {}).get("clauses") or (reply.result or {}).get("clause")), "result": reply.result, "asking": reply.asking, "topic": reply.topic,
            "state": reply.state, "trace": reply.trace, "cache": reply.cache_info, "query": reply.query,
            "cost": {"variable": reply.cost["variable"], "total": reply.cost["total"], "by_category": {k: v for k, v in reply.cost.items() if k not in ("total", "variable")}},
            "baseline": {"variable": b.cost["variable"], "total": b.cost["total"], "llm_calls": b.llm_calls, "tokens": b.tokens, "estimated": True},
            "tokens": reply.tokens, "llm_calls": reply.llm_calls, "latency_ms": round(reply.latency * 1000, 1),
            "verification_fallback": reply.verification_fallback, "version": version, "mock": config.LLM_PROVIDER == "mock",
            "warning": ({"message": reply.error, "hint": reply.error_hint} if reply.error else None),
            "quick": quick_replies(reply), "session_totals": dict(S["totals"]),
        }
        S["turns"].append(turn)
    return turn

@app.post("/api/reset")
def api_reset(body: dict):
    with E.lock: E.sessions.pop(body.get("session", ""), None)
    return {"ok": True}

@app.post("/api/feedback")
def api_feedback(f: FeedbackIn):
    if f.rating not in ("up", "down"): raise HTTPException(400, "rating must be 'up' or 'down'")
    S = E.session(f.session)
    t = S["turns"][f.turn] if 0 <= f.turn < len(S["turns"]) else None
    rec = {"ts": time.time(), "rating": f.rating, "note": (f.note or "")[:500],
           "question": t and t["user"], "answer": t and t["text"], "route": t and t["route"]}
    E.feedback.append(rec)
    try:
        with open(config.ROOT / "feedback.jsonl", "a", encoding="utf-8") as fh: fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError: pass
    return {"ok": True, "count": len(E.feedback)}

@app.get("/api/export")
def api_export(session: str):
    S = E.session(session)
    lines = ["# PolicyPaisa conversation", ""]
    for t in S["turns"]:
        lines += [f"**You:** {t['user']}", "", f"**PolicyPaisa:** {t['text']}", ""]
        if t["sources"]: lines += ["_Sources: " + ", ".join(s["id"] for s in t["sources"][:3]) + f" (policy {t['version']})_", ""]
    return PlainTextResponse("\n".join(lines), headers={"Content-Disposition": "attachment; filename=policypaisa-chat.md"})


# ------------------------------------------------------------------ policy, cache lab, analytics
@app.get("/api/policy")
def api_policy():
    v = {ver: [{"id": c, "title": t, "text": x} for c, t, x in clauses(ver)] for ver in sorted(POLICY)}
    base_ver, target_ver = ("v2", "v3") if "v3" in v else ("v1", "v2")
    old, new = {c["id"]: c for c in v[base_ver]}, {c["id"]: c for c in v[target_ver]}
    def norm(txt, ver):
        return txt.replace(ver, "").replace(POLICY[ver]["effective"], "")
    changes = [{"id": k, "title": new[k]["title"], "old": old[k]["text"], "new": new[k]["text"]}
               for k in new if k in old and norm(old[k]["text"], base_ver) != norm(new[k]["text"], target_ver)]
    return {"versions": v, "changes": changes, "diff_pair": [base_ver, target_ver],
            "effective": {k: POLICY[k]["effective"] for k in POLICY}, "active": config.ACTIVE_VERSION}

@app.post("/api/cache-lab")
def api_cache_lab(c: CacheLabIn):
    th = c.threshold if c.threshold is not None else config.CACHE_THRESHOLD
    va = c.version_a if c.version_a in POLICY else config.ACTIVE_VERSION
    vb = c.version_b if c.version_b in POLICY else config.ACTIVE_VERSION
    emb = E.embedder
    sa, sb = ConvState().update(c.a), ConvState().update(c.b)
    ka = GuardedCache.make_key(sa.topic, sa.facts(), sa.amount, va); kb = GuardedCache.make_key(sb.topic, sb.facts(), sb.amount, vb)
    qa, qb = emb.embed(f"{sa.topic} {c.a}"), emb.embed(f"{sb.topic} {c.b}")
    sim_g = float(qa @ qb)
    sim_n = float(emb.embed(c.a) @ emb.embed(c.b))
    g = GuardedCache(emb, th); g.store(ka, qa, "A"); g_hit = g.lookup(kb, qb)[0] is not None
    n = NaiveSemanticCache(th); n.store(emb.embed(c.a), "A"); n_hit = n.lookup(emb.embed(c.b))[0] is not None
    def facts(s, ver): return {"topic": s.topic, "grade": s.grade, "city": s.city_type, "amount": s.amount, "policy": ver}
    fa, fb = facts(sa, va), facts(sb, vb)
    diff = [k for k in fa if fa[k] != fb[k]]
    return {"threshold": th, "similarity": round(sim_n, 3), "similarity_keyed": round(sim_g, 3), "naive_reuse": n_hit, "guarded_reuse": g_hit,
            "facts_a": fa, "facts_b": fb, "differs": diff,
            "verdict": ("Safe to reuse: same facts, same policy version." if g_hit else
                        ("Blocked by the guard: " + ", ".join(diff) + " differ." if diff else "Different wording, too far apart to reuse.")),
            "naive_wrong": bool(n_hit and diff)}

@app.get("/api/eval")
def api_eval(split: str = "test"):
    if split not in ("test", "dev"): raise HTTPException(400, "split must be test or dev")
    df = dd.load_evaluation(config.RESULTS, split)
    bd = dd.load_report_cost_breakdown(config.RESULTS, split); cs = dd.load_cache_safety(config.RESULTS, split)
    convs = dd.load_conversations(config.DATA, split)
    rep = config.RESULTS / f"report_{split}.md"
    mock_report = rep.exists() and "LLM_PROVIDER=mock" in rep.read_text(encoding="utf-8")
    rows = json.loads(df.to_json(orient="records"))
    cs_rows = json.loads(cs.to_json(orient="records"))
    validity = dd.check_eval_validity(rows)
    verdict = dd.compute_verdict(rows, cs_rows)
    scalability = dd.load_scalability(config.RESULTS)
    return {"split": split, "rows": rows, "breakdown": json.loads(bd.to_json(orient="records")),
            "cache_safety": cs_rows, "conversations": len(convs), "turns": dd.conversation_turn_count(convs),
            "mock_report": mock_report, "validity": validity, "verdict": verdict,
            "scalability": scalability}

@app.post("/api/eval/run")
def api_eval_run(body: dict):
    """Re-run the ablation study with the CURRENT provider and save to results/."""
    split = body.get("split", "dev")
    if split not in ("test", "dev"): raise HTTPException(400, "split must be test or dev")
    only = body.get("only")
    limit = int(body.get("limit") or 0) or None
    names = [n for n in config.ABLATIONS if not only or n in only] or list(config.ABLATIONS)
    if config.LLM_PROVIDER != "mock" and not body.get("confirm"):
        n = sum(len(c["turns"]) for c in evalkit.load(f"conversations_{split}.jsonl")[:limit])
        raise HTTPException(409, f"This will run {len(names)} configuration(s) x {n} turns against {config.LLM_PROVIDER}. Confirm to proceed.")
    prev_timeout = config.REQUEST_TIMEOUT
    config.REQUEST_TIMEOUT = min(prev_timeout, 20.0)
    try:
        evalkit.run_and_save(split, only=names, version="v2", emb=E.embedder, limit=limit)
    finally:
        config.REQUEST_TIMEOUT = prev_timeout
    res = api_eval(split)
    res["mock"] = config.LLM_PROVIDER == "mock"
    return res


@app.post("/api/calculate")
def api_calculate(c: CalcIn):
    """Instant multi-category reimbursement estimator backed by the deterministic rule engine."""
    ver = c.version if c.version in POLICY else config.ACTIVE_VERSION
    grade = c.grade.upper() if c.grade and c.grade.upper() in ("A", "B", "C") else "B"
    city = "non-metro" if c.city_type == "non-metro" else "metro"
    facts = {"grade": grade, "city_type": city}
    items = []
    tot_claimed = tot_eligible = tot_excess = 0
    for topic, label in (("meals", "Meals (per day)"), ("cab", "Cab (per trip)"), ("hotel", "Hotel (per night)"), ("mobile", "Mobile & internet (per month)")):
        amt = max(0, int(getattr(c, topic, 0) or 0))
        r = rules.solve(topic, facts, amt, ver)
        tot_claimed += amt
        tot_eligible += r["eligible"]
        tot_excess += r["excess"]
        items.append({"topic": topic, "label": label, "limit": r["limit"], "claimed": amt,
                      "eligible": r["eligible"], "excess": r["excess"], "clause": r["clause"]})
    p = POLICY[ver]
    return {
        "version": ver, "grade": grade, "city_type": city, "items": items,
        "totals": {"claimed": tot_claimed, "eligible": tot_eligible, "excess": tot_excess,
                   "needs_receipt": any(x["claimed"] > p["receipt_above"] or (x["topic"] == "cab" and x["claimed"] > 0) for x in items),
                   "needs_dept_head": tot_claimed > p["dept_head_above"]},
        "rules": {"receipt_above": p["receipt_above"], "dept_head_above": p["dept_head_above"],
                  "submit_within_days": p["submit_within_days"], "payout_working_days": p["payout_working_days"]},
    }

def _hr_payload():
    claims = hr_store.list_claims()
    prs = hr_store.list_prs()
    outbox = hr_store.list_outbox()
    summary = {"pending": 0, "approved": 0, "rejected": 0, "needs_receipt": 0,
               "pending_inr": 0, "approved_inr": 0, "rejected_inr": 0, "needs_receipt_inr": 0,
               "open_prs": sum(1 for p in prs if p.get("status") == "open")}
    for c in claims:
        st = c.get("status", "pending")
        if st in summary:
            summary[st] += 1
            summary[st + "_inr"] += int(c.get("eligible") or c.get("claimed") or 0)
    return {
        "claims": claims,
        "prs": prs,
        "outbox": outbox,
        "summary": summary,
        "draft": hr_store.policy_draft(),
        "base_v2": POLICY["v2"],
        "v3_active": "v3" in POLICY,
        "active_version": config.ACTIVE_VERSION,
        "email_config": {
            "configured": notifier.email_configured(),
            "smtp_configured": notifier.smtp_configured(),
            "mode": notifier.active_transport(),
            "host": config.SMTP_HOST,
            "port": config.SMTP_PORT,
            "user": config.SMTP_USER,
            "pass_set": bool(config.SMTP_PASS),
            "sender": config.SMTP_FROM,
            "notify_emails": config.HR_NOTIFY_EMAILS,
            "webhook_url": config.EMAIL_WEBHOOK_URL,
            "webhook_secret_set": bool(config.EMAIL_WEBHOOK_SECRET),
            "brevo_set": bool(config.BREVO_API_KEY),
            "resend_set": bool(config.RESEND_API_KEY),
        },
    }


@app.get("/api/hr/auth")
def api_hr_auth(x_hr_token: Optional[str] = Header(default=None)):
    user = _valid_token(E.hr_tokens, x_hr_token)
    return {"authenticated": bool(user), "user": user, "hint_user": config.HR_USER}


@app.post("/api/hr/login")
def api_hr_login(body: LoginIn):
    u_ok = hmac.compare_digest(body.username.strip(), config.HR_USER)
    p_ok = hmac.compare_digest(body.password, config.HR_PASSWORD)
    if not (u_ok and p_ok):
        raise HTTPException(401, "Invalid HR username or password.")
    tok = secrets.token_urlsafe(32)
    with E.lock:
        E.hr_tokens[tok] = {"user": config.HR_USER, "exp": time.time() + 12 * 3600}
    return {"token": tok, "user": config.HR_USER, "hr": _hr_payload()}


@app.post("/api/hr/logout")
def api_hr_logout(x_hr_token: Optional[str] = Header(default=None)):
    if x_hr_token:
        with E.lock:
            E.hr_tokens.pop(x_hr_token, None)
    return {"ok": True}


@app.get("/api/hr")
def api_hr(_user: str = Depends(require_hr)):
    return _hr_payload()


async def _read_uploaded_receipts(files, categories=None):
    cats = list(categories or [])
    out = []
    for idx, up in enumerate(files or []):
        if not up or not getattr(up, "filename", None):
            continue
        content = await up.read()
        out.append({
            "filename": up.filename,
            "content": content,
            "content_type": getattr(up, "content_type", "") or "",
            "category": cats[idx] if idx < len(cats) else "general",
        })
    return out


def _parse_categories(raw) -> list:
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


@app.post("/api/hr/claims")
async def api_hr_submit(request: Request):
    ctype = (request.headers.get("content-type") or "").lower()
    receipts = []
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        try:
            c = ClaimIn(
                employee=str(form.get("employee") or "Employee"),
                employee_email=str(form.get("employee_email") or ""),
                grade=str(form.get("grade") or "B"),
                city_type=str(form.get("city_type") or "metro"),
                version=(str(form.get("version")) if form.get("version") else None),
                summary=str(form.get("summary") or "Reimbursement claim"),
                claimed=int(form.get("claimed") or 0),
                eligible=int(form.get("eligible") or 0),
                excess=int(form.get("excess") or 0),
                note=str(form.get("note") or ""),
            )
        except (ValueError, ValidationError) as e:
            raise HTTPException(400, f"Invalid claim submission: {e}")
        uploads = [f for f in form.getlist("receipts") if hasattr(f, "read") and getattr(f, "filename", None)]
        cats = _parse_categories(form.get("receipt_categories"))
        receipts = await _read_uploaded_receipts(uploads, cats)
    else:
        try:
            body = await request.json()
            c = ClaimIn.model_validate(body)
        except (ValueError, ValidationError) as e:
            raise HTTPException(422, str(e))
    try:
        rec, mail_rec, emp_mail_rec = hr_store.submit_claim_with_mail(
            c.employee, c.grade, c.city_type, c.summary, c.claimed, c.eligible, c.excess,
            c.note or "", c.version, employee_email=c.employee_email or "", receipts=receipts,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"claim": rec, "mail": mail_rec, "employee_mail": emp_mail_rec}


@app.post("/api/hr/claims/{claim_id}/receipts")
async def api_hr_upload_receipts(
    claim_id: str,
    receipts: list[UploadFile] = File(...),
    category: str = Form("general"),
    receipt_categories: Optional[str] = Form(None),
    actor: str = Form("Employee"),
):
    cats = _parse_categories(receipt_categories) or [category] * len(receipts)
    items = await _read_uploaded_receipts(receipts, cats)
    if not items:
        raise HTTPException(400, "Please attach at least one receipt file.")
    try:
        claim, added = hr_store.add_claim_receipts(claim_id, items, actor=actor)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not claim:
        raise HTTPException(404, "Claim not found.")
    return {"claim": claim, "added": added}


@app.get("/api/hr/claims/{claim_id}/receipts/{receipt_id}")
def api_hr_get_receipt(claim_id: str, receipt_id: str, _user: str = Depends(require_hr)):
    meta, path = hr_store.get_claim_receipt(claim_id, receipt_id)
    if not meta or not path:
        raise HTTPException(404, "Receipt not found.")
    safe_name = meta["filename"].replace('"', "")
    return FileResponse(
        path,
        media_type=meta.get("content_type") or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@app.post("/api/hr/claims/{claim_id}/appeal")
def api_hr_appeal(claim_id: str, body: ClaimPRIn):
    """Allow an employee to open a mistake-reversal Pull Request on an existing claim."""
    try:
        pr = hr_store.create_claim_pr(claim_id, body.to_status, body.reason, requested_by=body.requested_by or "Employee")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not pr:
        raise HTTPException(404, "Claim not found.")
    return {"pr": pr}


@app.post("/api/hr/claims/{claim_id}/decision")
def api_hr_decide(claim_id: str, d: DecisionIn, user: str = Depends(require_hr)):
    try:
        rec, mail_rec = hr_store.decide_claim(claim_id, d.status, d.hr_note or "", actor=user)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not rec:
        raise HTTPException(404, "Claim not found.")
    return {"claim": rec, "mail": mail_rec, "hr": _hr_payload()}


@app.post("/api/hr/claims/{claim_id}/undo")
def api_hr_undo(claim_id: str, d: PRReviewIn, user: str = Depends(require_hr)):
    rec, pr, mail_rec = hr_store.undo_mistake_claim(claim_id, reason=d.note or "Mistake approval/rejection reversed", actor=user)
    if not rec:
        raise HTTPException(404, "Claim not found.")
    return {"claim": rec, "pr": pr, "mail": mail_rec, "hr": _hr_payload()}


@app.post("/api/hr/prs/claim")
def api_hr_create_claim_pr(body: ClaimPRIn, user: str = Depends(require_hr)):
    try:
        pr = hr_store.create_claim_pr(body.claim_id, body.to_status, body.reason, requested_by=body.requested_by or user)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not pr:
        raise HTTPException(404, "Claim not found.")
    return {"pr": pr, "hr": _hr_payload()}


@app.post("/api/hr/prs/policy")
def api_hr_create_policy_pr(body: PolicyPRIn, user: str = Depends(require_hr)):
    pr = hr_store.create_policy_pr(body.patch, body.reason, requested_by=body.requested_by or user)
    return {"pr": pr, "hr": _hr_payload()}


@app.post("/api/hr/prs/{pr_id}/merge")
def api_hr_merge_pr(pr_id: str, body: PRReviewIn, user: str = Depends(require_hr)):
    pr, mail_rec = hr_store.merge_pr(pr_id, reviewer=user, note=body.note or "")
    if not pr:
        raise HTTPException(404, "Open PR not found.")
    if pr["kind"] == "policy_change":
        E.reset_policy_cache("v3")
    return {"pr": pr, "mail": mail_rec, "status": status(), "hr": _hr_payload()}


@app.post("/api/hr/prs/{pr_id}/close")
def api_hr_close_pr(pr_id: str, body: PRReviewIn, user: str = Depends(require_hr)):
    pr = hr_store.close_pr(pr_id, reviewer=user, note=body.note or "")
    if not pr:
        raise HTTPException(404, "Open PR not found.")
    return {"pr": pr, "hr": _hr_payload()}


@app.post("/api/hr/policy")
def api_hr_publish_policy(patch: dict, _user: str = Depends(require_hr)):
    v3, mail_rec, diffs = hr_store.publish_policy_v3(patch or {}, notify=True)
    E.reset_policy_cache("v3")
    return {"ok": True, "policy_v3": v3, "mail": mail_rec, "diffs": diffs, "status": status(), "hr": _hr_payload()}


@app.post("/api/hr/policy/reset")
def api_hr_reset_policy(_user: str = Depends(require_hr)):
    _, mail_rec = hr_store.reset_policy_v3(notify=True)
    E.reset_policy_cache("v3")
    return {"ok": True, "mail": mail_rec, "status": status(), "hr": _hr_payload()}


@app.post("/api/hr/policy/upload-pdf")
async def api_hr_upload_policy_pdf(
    file: UploadFile = File(...),
    publish: bool = Form(False),
    _user: str = Depends(require_hr),
):
    """Extract company reimbursement policy rules from an uploaded PDF and optionally publish as Policy v3."""
    fname = (file.filename or "policy.pdf").strip()
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(400, "Please upload a .pdf file.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(400, "Uploaded PDF file is empty.")
    if len(pdf_bytes) > 15 * 1024 * 1024:
        raise HTTPException(400, "PDF exceeds 15 MB limit.")
    try:
        parsed = policy_pdf.parse_policy_pdf(pdf_bytes, filename=fname)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"Could not read PDF: {e}")

    draft = hr_store._merge_policy_patch(hr_store.policy_draft(), parsed["patch"])
    diffs = hr_store._diff_policy(hr_store.policy_draft(), draft)
    mail_rec = None
    if publish:
        draft, mail_rec, diffs = hr_store.publish_policy_v3(parsed["patch"], notify=True)
        E.reset_policy_cache("v3")
    return {
        "ok": True,
        "filename": parsed["filename"],
        "pages": parsed["pages"],
        "extracted_chars": parsed["extracted_chars"],
        "method": parsed["method"],
        "preview": parsed["preview"],
        "patch": parsed["patch"],
        "draft": draft,
        "diffs": diffs,
        "published": bool(publish),
        "mail": mail_rec,
        "status": status(),
        "hr": _hr_payload(),
    }


@app.post("/api/hr/email-settings")
def api_hr_email_settings(s: EmailSettingsIn, _user: str = Depends(require_hr)):
    config.apply_email_settings(
        host=s.host, port=s.port, user=s.user, password=s.password,
        sender=s.sender, notify_emails=s.notify_emails,
        webhook_url=s.webhook_url, webhook_secret=s.webhook_secret,
        brevo_api_key=s.brevo_api_key, resend_api_key=s.resend_api_key,
    )
    test_res = None
    if s.test_to:
        test_res = notifier.send_email([s.test_to], "[PolicyPaisa] Email Test Notification",
                                       "Automated email notifications are working in PolicyPaisa HR Portal.")
    return {"ok": True, "test": test_res, "hr": _hr_payload()}

@app.get("/")
def index(): return FileResponse(WEB / "index.html")
app.mount("/static", StaticFiles(directory=WEB), name="static")
