"""The assistant. With every flag off it is the basic RAG baseline; each flag switches one optimisation on."""
import json, re, time
from dataclasses import dataclass, field
from . import config, rules, llm
from .config import Flags
from .costs import Ledger
from .state import ConvState, TOPIC_PATTERNS, parse_topic, parse_grade, parse_city_type, parse_amount, parse_multi_claims
from .embeddings import get_embedder, embed_documents
from .retrieval import VectorStore, BM25, Reranker, rrf
from .cache import GuardedCache
from .policy_data import clauses
from .tokens import estimate_tokens, numbers_in

SYSTEM = ("You are an HR reimbursement assistant. Answer ONLY from the policy excerpts and verified facts given. "
          "Cite the clause number. If a needed fact (grade, city type) is missing, ask for it. "
          "If the policy does not cover the question, say so and refer the employee to HR.")
GENERAL_SYSTEM = ("You are PolicyPaisa, a friendly and helpful AI assistant that also specializes in company HR "
                  "reimbursement policies. Reply naturally and concisely to greetings, small talk, and general questions. "
                  "If the user asks about company-specific reimbursement limits or claim rules, invite them to mention the "
                  "expense type (meals, cab, hotel, mobile, air travel, or claim process) so you can check the policy.")
ASK = {"grade": "your employee grade (A, B or C)", "city_type": "whether the city is metro or non-metro"}

_GREETING_RE = re.compile(
    r"^\s*(?:hi+|hii+|hlo+|helo+|hello+|hey+|hy+|hola|namaste|"
    r"good\s*(?:morning|afternoon|evening|night)|gm|ge|"
    r"how\s+(?:are|r)\s+(?:you|u)|how's\s+it\s+going|what'?s\s+up|whats\s+up|sup|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|help(?:\s+me)?)\b[\s!?.😊👋🙏]*$",
    re.I,
)
_THANKS_RE = re.compile(r"^\s*(?:thanks?(?:\s+you|\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|thx|ty|ok(?:ay)?|cool|great|nice|got\s+it)\b[\s!?.🙏👍]*$", re.I)
_BYE_RE = re.compile(r"^\s*(?:bye+|goodbye|see\s+(?:you|ya)|take\s+care|cya)\b[\s!?.👋]*$", re.I)
_REIMB_HINT_RE = re.compile(r"\b(reimburs\w*|claim\w*|expense\w*|policy|limit\w*|allowance\w*|eligib\w*|covered|per\s+(?:day|trip|night|month))\b", re.I)


def _smalltalk_kind(text):
    t = text.strip()
    if _GREETING_RE.match(t): return "greeting"
    if _THANKS_RE.match(t): return "thanks"
    if _BYE_RE.match(t): return "bye"
    return None

@dataclass
class Session:
    history: list = field(default_factory=list)      # (role, text)
    state: ConvState = field(default_factory=ConvState)

@dataclass
class Reply:
    text: str
    route: list
    tier: str = None
    cache_hit: bool = False
    sources: list = field(default_factory=list)
    cost: dict = field(default_factory=dict)
    latency: float = 0.0
    llm_calls: int = 0
    tokens: dict = field(default_factory=dict)
    verification_fallback: bool = False
    error: str = None
    error_hint: str = None
    trace: list = field(default_factory=list)      # [{step, detail, ms, usd}] for the UI timeline
    result: dict = None                            # rule-engine output (limit / eligible / excess ...)
    asking: list = field(default_factory=list)     # facts the assistant is asking for
    topic: str = None
    state: dict = field(default_factory=dict)
    cache_info: dict = None                        # {sim, threshold, hit}
    query: str = None

class Index:
    def __init__(self, version, embedder):
        self.version = version
        self.store = VectorStore(embedder)
        cl = clauses(version)
        texts = [f"{title}. {text}" for _, title, text in cl]
        vecs, self.embed_info = embed_documents(embedder, texts)   # reuses vectors for unchanged text + same model
        for (cid, title, _), t, v in zip(cl, texts, vecs):
            self.store.add(cid, t, {"version": version, "title": title}, vec=v)
        self.bm25 = BM25({c: d["text"] for c, d in self.store.docs.items()})

class Assistant:
    def __init__(self, flags: Flags = config.BASELINE, version=None, cache=None, embedder=None):
        self.flags = flags
        self.version = version or config.ACTIVE_VERSION
        self.embedder = embedder or get_embedder()
        self.index = Index(self.version, self.embedder)
        self.reranker = Reranker(self.embedder)
        self.cache = (cache or GuardedCache(self.embedder)) if flags.cache else None
        self.stats = {"verification_fallbacks": 0, "errors": 0}

    def set_embedder(self, embedder):
        """Switch embedding model: rebuild the index and drop cached query vectors (they belong to the old model)."""
        self.embedder = embedder
        self.index = Index(self.version, embedder)
        self.reranker = Reranker(embedder)
        if self.cache is not None:
            self.cache = GuardedCache(embedder)

    def embedder_info(self):
        d = self.embedder.describe(); d["index"] = dict(self.index.embed_info); return d

    def set_version(self, version):
        """Policy update: rebuild the index. Cached answers carry the old version in their key, so they can no longer match."""
        self.version = version
        self.index = Index(version, self.embedder)

    # ------------------------------------------------------------------ helpers
    def _complex(self, msg, topic):
        hits = sum(1 for _, pat in TOPIC_PATTERNS if re.search(pat, msg.lower()))
        return topic is None or hits > 1 or len(msg) > 300

    def _retrieve(self, led, query, top_k=None):
        f = self.flags
        self.index.store.check_compatible(self.embedder)
        qvec = self.embedder.embed(query); led.embed(query)
        if f.trim:
            vec = self.index.store.search(qvec, config.CANDIDATES, where={"version": self.version}); led.vector_op()
            kw = self.index.bm25.search(query, config.CANDIDATES); led.retrieval()
            cands = rrf([vec, kw])[:config.CANDIDATES]
            led.rerank(len(cands))
            k = top_k or config.OPTIMISED_TOP_K
            return self.reranker.rerank(query, qvec, cands, self.index.store)[:k]
        vec = self.index.store.search(qvec, config.BASELINE_TOP_K); led.vector_op(); led.retrieval()
        cands = [d for d, _ in vec]
        led.rerank(len(cands))
        return self.reranker.rerank(query, qvec, cands, self.index.store)    # basic stack: all 10 reranked chunks are sent

    def _verify(self, text, r, msg):
        """Numbers in the reply must come from the rule engine or the user's own message; a clause must be cited."""
        allowed = set()
        def collect(obj):
            if isinstance(obj, dict):
                for v in obj.values(): collect(v)
            elif isinstance(obj, list):
                for v in obj: collect(v)
            elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
                allowed.add(float(obj))
        collect(r)
        allowed |= numbers_in(msg)
        bad = numbers_in(text) - allowed
        return not bad and bool(re.search(r"§\s*\d", text))

    def _general_reply(self, sess, msg, led, route, step, done, smalltalk=None):
        """Handle greetings, small talk, and non-policy general chat without forcing policy citations."""
        fallbacks = {
            "greeting": "Hi! I'm PolicyPaisa, your HR reimbursement assistant. Ask me anything general, or ask about meals, cab, hotel, mobile, air travel, or claim rules.",
            "thanks": "You're welcome! Let me know if you need help with anything else.",
            "bye": "Goodbye! Feel free to come back anytime you have a question.",
        }
        fallback = fallbacks.get(
            smalltalk,
            "I'm currently in offline mock mode, so I can only answer reimbursement policy questions offline "
            "(meals, cab, hotel, mobile, air travel, or claim process). Connect a live model in Settings or .env for general chat.",
        )
        if config.LLM_PROVIDER == "mock":
            route.append("general(rule)")
            step("generate", "conversational reply")
            return done(fallback)

        tier = "large" if (not self.flags.routing or len(msg) > 300) else "small"
        route.append(f"general({tier})")
        step("route", f"{tier} model (general chat)")
        conv = "\n".join(f"{role.upper()}: {t}" for role, t in sess.history[-5:])
        try:
            res = llm.call(tier, GENERAL_SYSTEM, conv, purpose="general", max_tokens=300)
            led.llm(tier, res.tokens_in, res.tokens_out)
            step("generate", f"{tier} model · {res.tokens_in} in / {res.tokens_out} out tokens")
            return done(res.text.strip(), tier=tier)
        except llm.LLMError as e:
            self.stats["errors"] += 1
            route.append("error-fallback")
            step("generate", "model error → conversational fallback")
            return done(fallback, tier=tier, error=str(e), error_hint=e.hint)

    # ------------------------------------------------------------------ main entry
    def ask(self, sess: Session, msg: str) -> Reply:
        t0 = time.perf_counter(); f = self.flags; led = Ledger(); route = []
        trace = []; mark = [t0, 0.0]
        def step(name, detail=""):
            now = time.perf_counter(); tot = led.total
            trace.append({"step": name, "detail": detail, "ms": round((now - mark[0]) * 1000, 1), "usd": tot - mark[1]})
            mark[0], mark[1] = now, tot
        cache_info = None; query = None
        sess.history.append(("user", msg))
        need_state = f.state or f.cache or f.rules or f.routing
        st = sess.state
        prev_awaiting = list(st.awaiting)
        has_policy_signal = bool(
            parse_topic(msg)
            or parse_amount(msg) is not None
            or parse_city_type(msg)
            or parse_grade(msg, expecting="grade" in prev_awaiting)
        )
        smalltalk = _smalltalk_kind(msg) if (f.state and not has_policy_signal) else None
        multi = parse_multi_claims(msg) if (need_state and not smalltalk) else []
        if len(multi) > 1:
            claims = multi
            st.pending_claims = list(claims)
        elif st.pending_claims and not parse_topic(msg) and not smalltalk:
            claims = list(st.pending_claims)
        else:
            claims = []
            if need_state and parse_topic(msg):
                st.pending_claims = []
        if need_state and not smalltalk:
            st.update(msg)
        facts = st.facts() if need_state else {}
        r = None
        if need_state and claims:
            miss = []
            for t_item, _ in claims:
                for k_fact in rules.missing_facts(t_item, facts):
                    if k_fact not in miss:
                        miss.append(k_fact)
        else:
            miss = rules.missing_facts(st.topic, facts) if (need_state and st.topic) else []
        if need_state:
            detail = "general chat" if smalltalk else (f"multi({','.join(t for t, _ in claims)}); " + st.summary() if claims else st.summary())
            step("understand", detail)

        def done(text, **kw):
            led.shared()
            sess.history.append(("assistant", text))
            st.awaiting = []
            step("finish", "ledger closed")
            kw.setdefault("result", r); kw.setdefault("cache_info", cache_info); kw.setdefault("query", query)
            return Reply(text, route, cost=led.as_dict(), latency=time.perf_counter() - t0,
                         llm_calls=led.llm_calls, tokens=dict(led.tokens), trace=trace,
                         topic="multi" if claims else st.topic,
                         state={"topic": "multi" if claims else st.topic, "grade": st.grade, "city_type": st.city_type,
                                "amount": (r["totals"]["claimed"] if (claims and r and r.get("totals")) else st.amount)}, **kw)

        # 1. small talk, general chat, or free rule-based clarification
        if f.state:
            if smalltalk:
                reply = self._general_reply(sess, msg, led, route, step, done, smalltalk=smalltalk)
                st.awaiting = prev_awaiting
                return reply
            if st.topic is None and not claims:
                if _REIMB_HINT_RE.search(msg):
                    route.append("clarify(rule)")
                    return done("Which expense are you asking about: meals, cab, hotel, mobile, air travel, or the claim process?",
                                asking=["topic"])
                return self._general_reply(sess, msg, led, route, step, done)
            if miss:
                route.append("clarify(rule)"); st.awaiting = list(miss)
                text = "To give the right limit, please tell me " + " and ".join(ASK[k] for k in miss) + "?"
                reply = done(text, asking=list(miss)); st.awaiting = list(miss)   # remember what we asked for (done() clears it)
                return reply

        if claims:
            st.pending_claims = []

        # 2. guarded cache
        key = qvec = None
        if f.cache and (st.topic or claims) and not miss:
            cache_topic = ("multi:" + "|".join(f"{t}:{amt}" for t, amt in claims)) if claims else st.topic
            key = GuardedCache.make_key(cache_topic, facts, None if claims else st.amount, self.version)
            ctext = f"{cache_topic} {msg}"; qvec = self.embedder.embed(ctext); led.embed(ctext); led.vector_op()
            ans, sim, meta = self.cache.lookup_full(key, qvec)
            cache_info = {"sim": round(sim, 3) if sim > -1 else None, "threshold": self.cache.threshold, "hit": ans is not None}
            if ans is not None:
                route.append(f"cache-hit({sim:.2f})")
                step("cache", f"HIT  similarity {sim:.2f} ≥ {self.cache.threshold}; facts + policy {self.version} match")
                return done(ans, cache_hit=True, sources=meta.get("sources", []), result=meta.get("result"), tier=meta.get("tier"))
            route.append("cache-miss")
            step("cache", "miss" if sim < 0 else f"miss  best similarity {sim:.2f}")

        # 3. retrieve
        if f.state:
            if claims:
                hints = " ".join(rules.QUERY_HINT.get(t, t) for t, _ in claims)
                query = f"{msg} {hints}"
            else:
                query = f"{msg} {rules.QUERY_HINT.get(st.topic, st.topic)}"
        elif len(sess.history) > 2:   # basic stack: an LLM call rewrites follow-ups into a standalone question
            hist = "\n".join(f"{role.upper()}: {t}" for role, t in sess.history)
            try:
                res = llm.call("large", "Rewrite the last user message as a standalone search query.", hist, purpose="context", max_tokens=60)
                led.llm("large", res.tokens_in, res.tokens_out, "context"); query = res.text
                route.append("rewrite(llm)")
            except llm.LLMError:
                query = msg
        else:
            query = msg
        top_k = max(config.OPTIMISED_TOP_K, len(claims) + 1) if (f.trim and claims) else None
        ids = self._retrieve(led, query, top_k=top_k)
        step("retrieve", f"{'hybrid BM25+vector, reranked' if f.trim else 'vector top-10, reranked'} → {len(ids)} clauses: {', '.join(ids)}")
        chunks = "\n".join(f"[{c}] {self.index.store.docs[c]['text']}" for c in ids)
        route.append(f"retrieve(top{len(ids)})")

        # 4. rules
        if f.rules and not miss and (claims or st.topic):
            if claims:
                r = rules.solve_multi(claims, facts, self.version)
                route.append("rules(multi)")
                tot = (r or {}).get("totals")
                step("rules", f"{len(claims)} categories" + (f" → eligible ₹{tot['eligible']}, excess ₹{tot['excess']}" if tot else ""))
            else:
                r = rules.solve(st.topic, facts, st.amount, self.version)
                route.append("rules")
                step("rules", f"{r['clause']} → " + ", ".join(f"{k}={v}" for k, v in r.items() if k in ("limit", "eligible", "excess") ))

        # 5. prompt
        if f.state:
            prev = [f"{role.upper()}: {t}" for role, t in sess.history[-3:]]   # current turn plus the previous exchange
            conv = f"STATE: {st.summary()}\n" + "\n".join(prev)
        else:
            conv = "\n".join(f"{role.upper()}: {t}" for role, t in sess.history)
        user = f"CONVERSATION:\n{conv}\n\nPOLICY EXCERPTS:\n{chunks}\n"
        if r: user += f"\nVERIFIED_FACTS: {json.dumps(r, ensure_ascii=False)}\n"
        user += "\nAnswer the last user message."

        # 6. route to a model (use fast small tier whenever deterministic rules already verified the facts)
        tier = "large"
        if f.routing:
            tier = "small" if (r is not None or not self._complex(msg, st.topic)) else "large"
        route.append(f"model({tier})")
        step("route", f"{tier} model" + (" (complex or ambiguous)" if tier == "large" and f.routing else ""))

        # 7. generate (degrade gracefully if the API fails)
        err = herr = None
        try:
            res = llm.call(tier, SYSTEM, user, max_tokens=450 if claims else 300)
            led.llm(tier, res.tokens_in, res.tokens_out)
            text = res.text.strip()
            step("generate", f"{tier} model · {res.tokens_in} in / {res.tokens_out} out tokens")
        except llm.LLMError as e:
            err = str(e); herr = e.hint; self.stats["errors"] += 1
            text = rules.compose(r) if r else "Sorry, I cannot answer right now. Please try again shortly or contact HR."
            route.append("error-fallback")
            step("generate", "model error → rule-composed fallback" if r else "model error")

        # 8. verify
        vf = False
        if f.rules and r and err is None and not self._verify(text, r, msg):
            text = rules.compose(r); vf = True; self.stats["verification_fallbacks"] += 1
            route.append("verify-fallback")
        if f.rules and r and err is None:
            step("verify", "numbers traced to rules/user, clause cited" if not vf else "unsupported number → replaced by rule-composed text")

        # 9. store in cache only complete, successful, verified answers
        if f.cache and key is not None and err is None and not vf and "contact HR" not in text:
            self.cache.store(key, qvec, text, meta={"sources": ids, "result": r, "tier": tier})
            step("cache-store", "answer saved under its fact key")

        return done(text, tier=tier, sources=ids, verification_fallback=vf, error=err, error_hint=herr)
