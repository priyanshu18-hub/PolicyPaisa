"""PolicyPaisa dashboard — Streamlit presentation layer around the existing RAG pipeline."""
import hmac, html, os, re
import pandas as pd
import altair as alt
import streamlit as st

try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float, bool)):
            os.environ.setdefault(str(_k), str(_v))
except Exception:
    pass

from policypaisa import config, rules, hr_store, evalkit, notifier, llm
from policypaisa.embeddings import EmbedderUnavailableError
from policypaisa.pipeline import Assistant, Session
from policypaisa.policy_data import clauses, POLICY

hr_store.sync_policy_from_disk()
from policypaisa.dashboard_data import (
    conversation_turn_count,
    filter_evaluation,
    load_cache_safety,
    load_conversations,
    load_evaluation,
    load_report_cost_breakdown,
)

st.set_page_config(page_title="PolicyPaisa | HR Reimbursement", page_icon="₹", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
:root { --navy:#07182f; --panel:#0d213a; --panel2:#102943; --teal:#35d6c4; --text:#f5f8fc; --muted:#9fb2c8; }
.stApp { background: linear-gradient(135deg,#07182f 0%,#0a2038 100%); color:var(--text); }
[data-testid="stSidebar"] { background:#071527; border-right:1px solid rgba(255,255,255,.07); }
[data-testid="stHeader"] { background:transparent; }
.block-container { padding-top:1.5rem; padding-bottom:2rem; max-width:1450px; }
.hero { padding:1.35rem 1.5rem; border:1px solid rgba(53,214,196,.16); border-radius:18px; background:linear-gradient(135deg,rgba(16,41,67,.96),rgba(9,29,51,.96)); margin-bottom:1rem; }
.hero h1 { margin:0; font-size:2rem; letter-spacing:-.03em; }
.hero p { margin:.35rem 0 0; color:var(--muted); }
.kpi { min-height:124px; border-radius:16px; padding:1.05rem 1.1rem; border:1px solid rgba(255,255,255,.07); background:var(--panel); }
.kpi-label { color:var(--muted); font-size:.78rem; text-transform:uppercase; letter-spacing:.08em; }
.kpi-value { margin-top:.38rem; font-size:1.75rem; font-weight:730; color:var(--text); }
.kpi-sub { margin-top:.18rem; color:#a9bdd1; font-size:.82rem; }
.section-card { border-radius:16px; border:1px solid rgba(255,255,255,.07); background:rgba(13,33,58,.88); padding:1rem; }
.warning { border:1px solid rgba(255,190,92,.28); background:rgba(255,190,92,.08); color:#ffd58a; padding:.75rem 1rem; border-radius:12px; }
.soft-label { display:inline-block; border-radius:999px; padding:.23rem .55rem; background:rgba(53,214,196,.11); color:#74e4d6; font-size:.75rem; }
.policy-clause { border-left:3px solid #35d6c4; padding:.15rem .8rem .15rem 1rem; margin:.7rem 0; }
[data-testid="stMetric"] { background:var(--panel); border:1px solid rgba(255,255,255,.07); border-radius:14px; padding:.85rem; }
[data-testid="stMetricLabel"] { color:var(--muted); }
[data-testid="stChatMessage"] { background:rgba(13,33,58,.72); border:1px solid rgba(255,255,255,.06); border-radius:14px; }
div[data-testid="stDataFrame"] { border-radius:12px; overflow:hidden; }
button[kind="primary"] { background:#35d6c4; color:#07182f; border:0; font-weight:650; }
@keyframes ppFadeUp { from { opacity:0; transform:translateY(12px); } to { opacity:1; transform:none; } }
@keyframes ppPulse { 0% { box-shadow:0 0 0 0 rgba(53,214,196,.55); } 70% { box-shadow:0 0 0 9px rgba(53,214,196,0); } 100% { box-shadow:0 0 0 0 rgba(53,214,196,0); } }
@keyframes ppBorder { 0% { background-position:0% 50%; } 100% { background-position:200% 50%; } }
.pp-anim { animation: ppFadeUp .55s cubic-bezier(.22,1,.36,1) both; }
.pp-eyebrow { display:inline-flex; align-items:center; gap:8px; padding:4px 11px; border-radius:999px; background:rgba(53,214,196,.12); border:1px solid rgba(53,214,196,.28); color:#74e4d6; font-size:.78rem; font-weight:650; margin-bottom:.65rem; }
.pp-dot { width:8px; height:8px; border-radius:50%; background:#35d6c4; animation: ppPulse 2s infinite; }
.hero-anim { position:relative; overflow:hidden; }
.hero-anim::before { content:""; position:absolute; top:0; left:0; right:0; height:3px; background:linear-gradient(90deg,#35d6c4,#f2a33a,#35d6c4); background-size:200% 100%; animation: ppBorder 4s linear infinite; }
.pp-flow { display:grid; grid-template-columns:repeat(5,1fr); gap:10px; margin:.6rem 0 1.2rem; }
.pp-fstep { border-radius:14px; padding:.85rem; border:1px solid rgba(255,255,255,.08); background:rgba(13,33,58,.9); transition:transform .18s ease, border-color .18s ease; animation: ppFadeUp .55s cubic-bezier(.22,1,.36,1) both; }
.pp-fstep:hover { transform:translateY(-3px); border-color:rgba(53,214,196,.45); }
.pp-fnum { display:inline-block; font-size:.72rem; font-weight:700; padding:2px 7px; border-radius:6px; background:rgba(53,214,196,.14); color:#74e4d6; margin-bottom:6px; }
.pp-usp-grid { display:grid; grid-template-columns:repeat(3,1fr); gap:12px; margin:.6rem 0 1.2rem; }
.pp-usp { border-radius:16px; padding:1rem; border:1px solid rgba(255,255,255,.08); background:rgba(13,33,58,.92); transition:transform .2s ease, border-color .2s ease; animation: ppFadeUp .6s cubic-bezier(.22,1,.36,1) both; }
.pp-usp:hover { transform:translateY(-3px); border-color:rgba(242,163,58,.45); }
.pp-usp.feat { border-color:rgba(53,214,196,.35); background:linear-gradient(155deg,rgba(16,41,67,.96),rgba(13,48,54,.92)); }
.pp-usp h4 { margin:0 0 .35rem; font-size:1rem; color:var(--text); }
.pp-usp p { margin:0; font-size:.86rem; color:var(--muted); line-height:1.45; }
.pp-cmp { width:100%; border-collapse:collapse; font-size:.88rem; background:rgba(13,33,58,.92); border-radius:14px; overflow:hidden; border:1px solid rgba(255,255,255,.08); }
.pp-cmp th, .pp-cmp td { padding:.7rem .85rem; text-align:left; border-bottom:1px solid rgba(255,255,255,.07); vertical-align:top; }
.pp-cmp th { font-size:.75rem; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); }
.pp-cmp .ours { background:rgba(53,214,196,.09); border-left:2px solid rgba(53,214,196,.5); border-right:2px solid rgba(53,214,196,.5); }
@keyframes ppMarquee { 0% { transform:translateX(0); } 100% { transform:translateX(-50%); } }
.pp-marquee-wrap { overflow:hidden; border-radius:12px; border:1px solid rgba(255,255,255,.08); background:rgba(13,33,58,.88); padding:8px 0; margin:.65rem 0 1rem; }
.pp-marquee-track { display:flex; width:max-content; animation:ppMarquee 26s linear infinite; }
.pp-marquee-wrap:hover .pp-marquee-track { animation-play-state:paused; }
.pp-mpill { display:inline-block; margin-right:10px; padding:4px 11px; border-radius:999px; background:rgba(53,214,196,.1); border:1px solid rgba(53,214,196,.22); color:#bfece6; font-size:.78rem; white-space:nowrap; }
@media (max-width:980px) { .pp-flow, .pp-usp-grid { grid-template-columns:1fr; } }
</style>
""", unsafe_allow_html=True)

# Sidebar
with st.sidebar:
    st.markdown("###  **PolicyPaisa**")
    st.caption("HR reimbursement intelligence")
    st.session_state.setdefault("nav_page", "Home")
    page = st.radio(
        "Workspace",
        ["Home", "Overview", "AI Assistant", "Claim Calculator", "HR Portal", "Cost Analytics", "Quality Lab", "Policy Library", "Admin Settings"],
        key="nav_page",
        label_visibility="collapsed",
    )
    st.divider()

    versions_avail = sorted(POLICY.keys(), reverse=True)
    version = st.radio("Policy version", versions_avail, horizontal=True)

    st.caption("Evaluation data")
    split = st.selectbox("Dataset", ["test", "dev"], format_func=lambda s: f"{s.upper()} · synthetic")

    if st.session_state.get("admin_authed"):
        with st.expander("Optimisation settings (Admin)", expanded=False):
            flags = config.Flags(
                state=st.toggle("State + clarifications", True),
                trim=st.toggle("Trimmed hybrid retrieval", True),
                cache=st.toggle("Guarded cache", True),
                routing=st.toggle("Model routing", True),
                rules=st.toggle("Rules + verification", True),
            )
        inr_rate = st.number_input("₹ per 1 USD (Admin)", min_value=1.0, value=float(config.USD_TO_INR), step=0.5)
        if st.button("Reset workspace", use_container_width=True):
            for k in ("sess", "base_sess", "log", "query_log", "tot", "key", "bot", "base"):
                st.session_state.pop(k, None)
            st.rerun()
    else:
        flags = st.session_state.get("admin_flags", config.FULL)
        inr_rate = float(config.USD_TO_INR)
        st.caption("Settings locked (Admin only)")

key = (flags, version)
if st.session_state.get("key") != key:
    old = st.session_state.get("bot")
    try:
        bot = Assistant(flags, version=version)
    except EmbedderUnavailableError as exc:       # EMBEDDER=sbert but SBERT cannot be used: show why, never fall back silently
        st.error(f"**Embedding model unavailable.** {exc}")
        st.stop()
    if old is not None and old.cache is not None and bot.cache is not None:
        bot.cache = old.cache
    st.session_state.update(key=key, bot=bot, base=Assistant(config.BASELINE, version=version))
    st.session_state.setdefault("sess", Session())
    st.session_state.setdefault("base_sess", Session())

if "log" not in st.session_state:
    st.session_state.log = []
if "query_log" not in st.session_state:
    st.session_state.query_log = []

bot = st.session_state.bot
base = st.session_state.base
log = st.session_state.log
query_log = st.session_state.query_log

# Shared evaluation data
df = load_evaluation(config.RESULTS, split)
conversations = load_conversations(config.DATA, split)
turn_count = conversation_turn_count(conversations)
breakdown = load_report_cost_breakdown(config.RESULTS, split)
cache_safety = load_cache_safety(config.RESULTS, split)
_rep_file = config.RESULTS / f"report_{split}.md"
report_is_mock = _rep_file.exists() and "LLM_PROVIDER=mock" in _rep_file.read_text(encoding="utf-8")

st.markdown(
    f'<div class="{"warning" if (config.LLM_PROVIDER == "mock" or report_is_mock) else "soft-label"}">'
    f'<b>Chat model:</b> {"Offline mock" if config.LLM_PROVIDER == "mock" else f"{config.LLM_PROVIDER} ({config.SMALL_MODEL} / {config.LARGE_MODEL})"} · '
    f'<b>Saved {split.upper()} report:</b> {"Mock-generated (re-run with live model in Cost Analytics)" if report_is_mock else "Live-model evaluated"}.</div>',
    unsafe_allow_html=True,
)

_ei = bot.embedder_info()
_fb = f' <b>Automatic fallback:</b> {html.escape(_ei["fallback_reason"])}. Install sentence-transformers or set EMBEDDER=hash to silence this.' if _ei["fallback_reason"] else ""
_cls = "warning" if _ei["fallback_reason"] else "soft-label"
st.markdown(f'<div class="{_cls}" style="margin-top:.6rem"><b>Embedding model:</b> {html.escape(_ei["model_id"])} · {_ei["dim"]}-d · device {html.escape(str(_ei["device"]))} · requested {html.escape(str(_ei["requested"]))}.{_fb} '
            f'Index: {_ei["index"]["misses"]} chunks embedded, {_ei["index"]["hits"]} reused ({_ei["index"]["cache"]}). '
            f'Measured embedding time so far: {_ei["stats"]["seconds"]:.2f} s for {_ei["stats"]["texts"]} texts (local compute, no API fee).</div>', unsafe_allow_html=True)


def kpi_card(label, value, sub=""):
    st.markdown(f'<div class="kpi"><div class="kpi-label">{html.escape(label)}</div><div class="kpi-value">{html.escape(str(value))}</div><div class="kpi-sub">{html.escape(sub)}</div></div>', unsafe_allow_html=True)


def chart_theme(chart):
    return chart.configure_view(fill="#0d213a", stroke=None).configure_axis(
        labelColor="#9fb2c8", titleColor="#9fb2c8", gridColor="#203b58"
    ).configure_title(color="#f5f8fc")


def _go_page(target):
    st.session_state["nav_page"] = target


def fmt_inr(usd_val):
    r = float(usd_val or 0.0) * inr_rate
    if r == 0: return "₹0"
    if r < 0.0001: return "<₹0.0001"
    if r < 0.01: return f"₹{r:.4f}"
    if r < 1: return f"₹{r:.3f}"
    if r < 100: return f"₹{r:.2f}"
    return f"₹{r:,.2f}"


def donut_chart(data_df, cat_col, val_col, title="", colors=None):
    enc_color = alt.Color(f"{cat_col}:N", title=None)
    if colors:
        enc_color = alt.Color(f"{cat_col}:N", scale=alt.Scale(range=colors), title=None)
    return chart_theme(
        alt.Chart(data_df).mark_arc(innerRadius=54, outerRadius=95).encode(
            theta=alt.Theta(f"{val_col}:Q", stack=True),
            color=enc_color,
            tooltip=[cat_col, alt.Tooltip(f"{val_col}:Q", format=",.4f")],
        ).properties(height=250, title=title)
    )


if page == "Home":
    st.markdown(
        '<div class="hero hero-anim pp-anim">'
        '<div class="pp-eyebrow"><span class="pp-dot"></span>Guarded RAG · Cost-Aware HR Intelligence</div>'
        '<h1>Welcome to PolicyPaisa — answers that cost paise, not rupees</h1>'
        '<p>Inspired by modern HR platforms like Keka for clean self-service, upgraded with a deterministic rule engine, '
        'fact-guarded semantic cache, clause citations, and a live ₹ cost ledger.</p></div>'
        '<div class="pp-marquee-wrap"><div class="pp-marquee-track">'
        '<span class="pp-mpill">🍽️ Meals §2.1</span><span class="pp-mpill">🚕 Metro Cab §3.1</span><span class="pp-mpill">🏨 Hotel Stay §4.1</span>'
        '<span class="pp-mpill">📱 Mobile &amp; Wi-Fi §5.1</span><span class="pp-mpill">✈️ Air Rules §6.1</span><span class="pp-mpill">🛡️ GuardedCache</span>'
        '<span class="pp-mpill">⚖️ Number Verifier</span><span class="pp-mpill">🔁 Mistake-Reversal PRs</span><span class="pp-mpill">📊 Live ₹ Ledger</span>'
        '<span class="pp-mpill">🍽️ Meals §2.1</span><span class="pp-mpill">🚕 Metro Cab §3.1</span><span class="pp-mpill">🏨 Hotel Stay §4.1</span>'
        '<span class="pp-mpill">📱 Mobile &amp; Wi-Fi §5.1</span><span class="pp-mpill">✈️ Air Rules §6.1</span><span class="pp-mpill">🛡️ GuardedCache</span>'
        '<span class="pp-mpill">⚖️ Number Verifier</span><span class="pp-mpill">🔁 Mistake-Reversal PRs</span><span class="pp-mpill">📊 Live ₹ Ledger</span>'
        '</div></div>',
        unsafe_allow_html=True,
    )

    h1, h2, h3, h4 = st.columns(4)
    with h1:
        provider_label = config.PROVIDERS.get(config.LLM_PROVIDER, {}).get("label", "Offline Mock")
        kpi_card("Model provider", provider_label, "Live LLM" if config.LLM_PROVIDER != "mock" else "Simulated offline")
    with h2:
        kpi_card("Active models", config.SMALL_MODEL if config.LLM_PROVIDER != "mock" else "mock", f"Large: {config.LARGE_MODEL}" if config.LLM_PROVIDER != "mock" else "Configure .env to switch")
    with h3:
        kpi_card("Policy version", version.upper(), f"{len(clauses(version))} indexed clauses")
    with h4:
        full_row = df[df["config"] == "full"] if not df.empty else pd.DataFrame()
        saving = f"{full_row['saving_var_pct'].iloc[0]:.1f}%" if not full_row.empty else "n/a"
        kpi_card("Measured saving", saving, f"{split.upper()} split vs baseline")

    st.markdown("#### How every query works in 5 stages")
    st.markdown(
        '<div class="pp-flow">'
        '<div class="pp-fstep"><span class="pp-fnum">01</span><br><b>Free State &amp; Clarify</b><br><span style="color:#9fb2c8;font-size:.82rem">Extracts topic, grade, city &amp; ₹ in &lt;1 ms at ₹0 LLM spend.</span></div>'
        '<div class="pp-fstep"><span class="pp-fnum">02</span><br><b>Fact-Guarded Cache</b><br><span style="color:#9fb2c8;font-size:.82rem">Requires exact grade, city, amount &amp; version match before reuse.</span></div>'
        '<div class="pp-fstep"><span class="pp-fnum">03</span><br><b>Hybrid Top-3 RRF</b><br><span style="color:#9fb2c8;font-size:.82rem">BM25 + local MiniLM vectors trim 10 chunks down to top 3.</span></div>'
        '<div class="pp-fstep"><span class="pp-fnum">04</span><br><b>Rules + Router</b><br><span style="color:#9fb2c8;font-size:.82rem">Computes limits in code; routes routine queries to small tier.</span></div>'
        '<div class="pp-fstep"><span class="pp-fnum">05</span><br><b>Verifier &amp; ₹ Ledger</b><br><span style="color:#9fb2c8;font-size:.82rem">Checks all numbers, cites §clauses, and compares vs baseline.</span></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### Why PolicyPaisa is better than generic AI & legacy portals")
    st.markdown(
        '<div class="pp-usp-grid">'
        '<div class="pp-usp feat"><h4>🛡️ Fact-Guarded Semantic Cache</h4><p>Similarity-only caches hand Grade A limits to Grade C users. PolicyPaisa keys on (topic, grade, city, amount, version) first — <b>0 wrong reuses</b> on 16 trap pairs.</p></div>'
        '<div class="pp-usp"><h4>⚖️ Zero-Hallucination Rule Verifier</h4><p>Reimbursement math runs in deterministic code (<code>rules.py</code>). Every number in the LLM reply is verified and must cite a policy <code>§clause</code>.</p></div>'
        '<div class="pp-usp"><h4>📊 Live Per-Turn ₹ Cost Ledger</h4><p>Tracks LLM, retrieval, rerank, and infra costs side-by-side against a 10-chunk Basic RAG baseline with 5 live optimisation toggles.</p></div>'
        '<div class="pp-usp"><h4>🧠 ₹0 Multi-Turn Memory</h4><p>Resolves follow-ups like <i>"What about Mumbai?"</i> locally in &lt;1 ms without spending tokens on LLM query rewrites.</p></div>'
        '<div class="pp-usp"><h4>🔍 Local Hybrid Search</h4><p>Runs <code>all-MiniLM-L6-v2</code> locally with disk-cached vectors + BM25 RRF — zero embedding API fees.</p></div>'
        '<div class="pp-usp"><h4>🔁 Claim Calculator &amp; HR PRs</h4><p>Instant ₹0 trip estimator, HR Approvals Queue, Git-style mistake-reversal PRs, and live Policy v3 updates with cache reset.</p></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### Head-to-head comparison")
    st.markdown(
        '<table class="pp-cmp pp-anim">'
        '<thead><tr><th>Capability</th><th class="ours">PolicyPaisa</th><th>Generic AI / Basic RAG</th><th>Legacy Expense Portals</th></tr></thead>'
        '<tbody>'
        '<tr><td><b>Rupee math &amp; limit accuracy</b></td><td class="ours"><b>✓ Deterministic + Verified</b><br><span style="color:#9fb2c8">Rule math + §clause guard</span></td><td>~ LLM mental math risk</td><td>✓ Static forms, no AI Q&amp;A</td></tr>'
        '<tr><td><b>Semantic cache safety</b></td><td class="ours"><b>✓ Fact &amp; version guarded</b><br><span style="color:#9fb2c8">0 wrong reuses across grades</span></td><td>✕ Similarity-only or none</td><td>✕ No semantic Q&amp;A cache</td></tr>'
        '<tr><td><b>Cost visibility &amp; routing</b></td><td class="ours"><b>✓ Live ₹ ledger + 5 flags</b><br><span style="color:#9fb2c8">Small/large tier + baseline diff</span></td><td>✕ Opaque full-context spend</td><td>– No AI cost telemetry</td></tr>'
        '<tr><td><b>Policy v1 → v2 → v3 updates</b></td><td class="ours"><b>✓ Version-keyed + auto reset</b><br><span style="color:#9fb2c8">Zero stale cached limits</span></td><td>~ Manual re-index needed</td><td>~ Static PDF uploads</td></tr>'
        '<tr><td><b>HR workflow &amp; reversals</b></td><td class="ours"><b>✓ Calculator + Appeal PRs</b><br><span style="color:#9fb2c8">Audit trail &amp; SMTP alerts</span></td><td>✕ Chat-only dead end</td><td>✓ Queue without PR diffs</td></tr>'
        '</tbody></table><br>',
        unsafe_allow_html=True,
    )

    st.markdown("#### Quick navigation")
    n1, n2, n3, n4 = st.columns(4)
    with n1:
        st.markdown('<div class="section-card"><b>AI Assistant</b><br><span style="color:#9fb2c8;font-size:.9rem">Chat for greetings, general queries, or policy limits with live ₹ cost tracking.</span></div>', unsafe_allow_html=True)
        st.button("Open AI Assistant", type="primary", use_container_width=True, on_click=_go_page, args=("AI Assistant",))
    with n2:
        st.markdown('<div class="section-card"><b>Claim Calculator</b><br><span style="color:#9fb2c8;font-size:.9rem">Interactive ₹ sliders &amp; pie chart for eligible trip reimbursements.</span></div>', unsafe_allow_html=True)
        st.button("Open Claim Calculator", use_container_width=True, on_click=_go_page, args=("Claim Calculator",))
    with n3:
        st.markdown('<div class="section-card"><b>Cost &amp; Graphs</b><br><span style="color:#9fb2c8;font-size:.9rem">Explore ₹ bar/line graphs, pie charts, and monthly savings projections.</span></div>', unsafe_allow_html=True)
        st.button("View Cost Analytics", use_container_width=True, on_click=_go_page, args=("Cost Analytics",))
    with n4:
        st.markdown('<div class="section-card"><b>Policy Library</b><br><span style="color:#9fb2c8;font-size:.9rem">Search v1 and v2 reimbursement clauses and inspect retrieved sections.</span></div>', unsafe_allow_html=True)
        st.button("Browse Policy Library", use_container_width=True, on_click=_go_page, args=("Policy Library",))

    st.markdown("#### What you can ask")
    st.markdown(
        "- **Greetings & general chat:** `hii`, `hlo`, `how are you?`, `what can you do?`, or general questions\n"
        "- **Expense limits:** *What is the cab limit for Grade B in a metro city?*\n"
        "- **Claim eligibility:** *My hotel stay was ₹5,500 in Mumbai for Grade A. How much is eligible?*\n"
        "- **Rules & process:** *How many days do I have to submit a claim?* · *Do I need a receipt?*"
    )

elif page == "Overview":
    st.markdown("<div class=\"hero\"><h1>Operations Overview</h1><p>Measured cost performance across synthetic reimbursement evaluation data</p></div>", unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        kpi_card("Evaluated conversations", f"{len(conversations):,}", f"{split.upper()} synthetic set")
    with c2:
        kpi_card("Conversation turns", f"{turn_count:,}", "All synthetic turns")
    with c3:
        if not df.empty:
            full_row = df[df["config"] == "full"]
            value = full_row["var_cost_per_conv"].iloc[0] * len(conversations) if not full_row.empty else 0
            kpi_card("Optimised variable cost", fmt_inr(value), f"Across evaluated conversations (1 USD = ₹{inr_rate:g})")
        else:
            kpi_card("Optimised variable cost", "n/a", "No result CSV found")
    with c4:
        if not df.empty:
            full_row = df[df["config"] == "full"]
            saving = full_row["saving_var_pct"].iloc[0] if not full_row.empty else 0
            kpi_card("Variable cost saving", f"{saving:.1f}%", "Against baseline · same dataset")
        else:
            kpi_card("Variable cost saving", "n/a", "No result CSV found")

    left, mid, right = st.columns([1.3, 1, 1])
    with left:
        st.markdown("#### Cost profile by configuration (₹)")
        if df.empty:
            st.info("No evaluation CSV is available for this split.")
        else:
            cost_mode = st.segmented_control("Cost view", ["Variable", "Fully loaded"], default="Variable", label_visibility="collapsed")
            field = "var_cost_per_conv" if cost_mode == "Variable" else "total_cost_per_conv"
            chart_df = df[["config", field]].copy()
            chart_df["cost_inr"] = chart_df[field] * inr_rate
            chart = alt.Chart(chart_df).mark_line(point=True, strokeWidth=3).encode(
                x=alt.X("config:N", title="Configuration", sort=df["config"].tolist()),
                y=alt.Y("cost_inr:Q", title="₹ per conversation"),
                color=alt.value("#35d6c4"),
                tooltip=[alt.Tooltip("config:N", title="Config"), alt.Tooltip("cost_inr:Q", title="₹ / conv", format=",.4f")],
            )
            st.altair_chart(chart_theme(chart), use_container_width=True)

    with mid:
        st.markdown("#### Baseline vs optimised (₹)")
        if df.empty:
            st.info("No evaluation comparison is available.")
        else:
            base_row = df[df["config"] == "baseline"]
            full_row = df[df["config"] == "full"]
            compare = pd.DataFrame({
                "Mode": ["Baseline", "Optimised"],
                "Cost (₹)": [base_row["var_cost_per_conv"].iloc[0] * inr_rate, full_row["var_cost_per_conv"].iloc[0] * inr_rate],
            }) if not base_row.empty and not full_row.empty else pd.DataFrame()
            if not compare.empty:
                bar = alt.Chart(compare).mark_bar(cornerRadiusTopLeft=8, cornerRadiusTopRight=8).encode(
                    x=alt.X("Mode:N", title=None), y=alt.Y("Cost (₹):Q", title="₹ per conversation"),
                    color=alt.Color("Mode:N", scale=alt.Scale(domain=["Baseline", "Optimised"], range=["#6f8298", "#35d6c4"]), legend=None),
                    tooltip=["Mode", alt.Tooltip("Cost (₹):Q", format=",.4f")],
                )
                st.altair_chart(chart_theme(bar), use_container_width=True)

    with right:
        st.markdown("#### Cost share pie chart (₹)")
        if breakdown.empty:
            st.info("No cost breakdown table available.")
        else:
            pie_mode = st.segmented_control("Pie mode", ["Optimised", "Baseline"], default="Optimised", label_visibility="collapsed")
            col_name = "optimised" if pie_mode == "Optimised" else "baseline"
            pie_df = breakdown[breakdown[col_name] > 0][["category", col_name]].copy()
            pie_df["category"] = pie_df["category"].str.replace("_", " ").str.title()
            pie_df["cost_inr"] = pie_df[col_name] * inr_rate
            st.altair_chart(donut_chart(pie_df, "category", "cost_inr"), use_container_width=True)

    st.markdown("#### Evaluation snapshot (in ₹)")
    if not df.empty:
        snap = df[["config", "var_cost_per_conv", "saving_var_pct", "answer_acc", "conv_success", "cache_hits", "llm_calls"]].copy()
        snap["var_cost_per_conv"] = snap["var_cost_per_conv"].map(fmt_inr)
        st.dataframe(snap.rename(columns={
            "config":"Configuration", "var_cost_per_conv":"Variable cost / conv (₹)", "saving_var_pct":"Variable saving %",
            "answer_acc":"Answer accuracy", "conv_success":"Conversation success", "cache_hits":"Cache hits", "llm_calls":"LLM calls"
        }), use_container_width=True, hide_index=True)

elif page == "AI Assistant":
    st.markdown("<div class=\"hero\"><h1>AI Assistant</h1><p>Policy-grounded, multi-turn reimbursement support &amp; general AI chat (costs in ₹)</p></div>", unsafe_allow_html=True)

    chat_col, detail_col = st.columns([1.45, .85])
    with chat_col:
        starters = [
            ("Say Hi", "hii"),
            ("Cab limit (Grade B, metro)", "What is the cab limit for Grade B in a metro city?"),
            ("Hotel ₹5,500 Mumbai", "My hotel stay in Mumbai was ₹5,500 for Grade A. How much is eligible?"),
            ("Claim deadline", "How many days do I have to submit a claim?"),
        ]
        scols = st.columns(len(starters))
        clicked_starter = None
        for col, (lbl, prompt) in zip(scols, starters):
            if col.button(lbl, use_container_width=True):
                clicked_starter = prompt

        for m in log:
            with st.chat_message(m["role"]):
                st.write(m["text"])
                if m["role"] == "assistant":
                    cost = m["cost"]
                    with st.expander(f"Answer explanation · {fmt_inr(cost['total'])} total"):
                        st.write("**Route:** " + " → ".join(m["route"]))
                        st.write("**Relevant clauses:** " + (", ".join(m["sources"]) or "No clause retrieved; cache, clarification, general chat or rule-based response"))
                        ledger = pd.DataFrame([{"Category": k.replace("_", " ").title(), "Cost (₹)": v * inr_rate} for k, v in cost.items() if k not in ("total", "variable")])
                        st.dataframe(ledger, use_container_width=True, hide_index=True)

        typed = st.chat_input("Ask anything or ask about meals, cab, hotel, mobile, air travel or claim process")
        msg = clicked_starter or typed
        if msg:
            log.append({"role": "user", "text": msg})
            reply = bot.ask(st.session_state.sess, msg)
            baseline_reply = base.ask(st.session_state.base_sess, msg)
            log.append({"role": "assistant", "text": reply.text, "route": reply.route, "sources": reply.sources,
                        "cost": reply.cost, "baseline_cost": baseline_reply.cost, "tier": reply.tier,
                        "cache_hit": reply.cache_hit, "verification_fallback": reply.verification_fallback,
                        "latency_ms": reply.latency * 1000})
            query_log.append({"Question": msg, "Answer": reply.text, "Sources": ", ".join(reply.sources) or "—",
                              "Optimised cost": reply.cost["total"], "Baseline cost": baseline_reply.cost["total"],
                              "Route": " → ".join(reply.route), "Cache": "Hit" if reply.cache_hit else "Miss / bypass",
                              "Model tier": reply.tier or "rule / cache / clarify"})
            totals = st.session_state.setdefault("tot", [0.0, 0.0, 0.0, 0.0])
            totals[0] += reply.cost["variable"]
            totals[1] += baseline_reply.cost["variable"]
            totals[2] += reply.cost["total"]
            totals[3] += baseline_reply.cost["total"]
            st.rerun()

    with detail_col:
        st.markdown("#### Live session cost (₹)")
        totals = st.session_state.get("tot", [0.0, 0.0, 0.0, 0.0])
        m1, m2 = st.columns(2)
        m1.metric("Optimised", fmt_inr(totals[2]))
        m2.metric("Baseline", fmt_inr(totals[3]))
        if totals[3] > 0:
            saving = 100 * (totals[3] - totals[2]) / totals[3]
            st.metric("Total cost saving", f"{saving:.1f}%")
        st.caption(f"Converted at 1 USD = ₹{inr_rate:g}. Shadow baseline uses the same messages.")

        if query_log:
            trend_rows = []
            for idx_q, qitem in enumerate(query_log, 1):
                trend_rows.append({"Turn": f"T{idx_q}", "Mode": "Optimised", "Cost (₹)": qitem["Optimised cost"] * inr_rate})
                trend_rows.append({"Turn": f"T{idx_q}", "Mode": "Baseline", "Cost (₹)": qitem["Baseline cost"] * inr_rate})
            tchart = alt.Chart(pd.DataFrame(trend_rows)).mark_line(point=True, strokeWidth=2.5).encode(
                x=alt.X("Turn:N", title="Turn"), y=alt.Y("Cost (₹):Q", title="₹"),
                color=alt.Color("Mode:N", scale=alt.Scale(domain=["Baseline", "Optimised"], range=["#6f8298", "#35d6c4"])),
                tooltip=["Turn", "Mode", alt.Tooltip("Cost (₹):Q", format=",.4f")],
            ).properties(height=180, title="Turn-by-turn cost (₹)")
            st.altair_chart(chart_theme(tchart), use_container_width=True)

            last_cost = log[-1]["cost"]
            pie_rows = [{"Category": k.replace("_", " ").title(), "Cost (₹)": v * inr_rate}
                        for k, v in last_cost.items() if k not in ("total", "variable") and v > 0]
            if pie_rows:
                st.altair_chart(donut_chart(pd.DataFrame(pie_rows), "Category", "Cost (₹)", title="Last answer cost share"), use_container_width=True)

            selected = st.selectbox("Select a query", range(len(query_log)), format_func=lambda i: query_log[i]["Question"][:48])
            item = query_log[selected]
            st.markdown("**Answer**")
            st.write(item["Answer"])
            st.markdown("**Policy sources**")
            st.write(item["Sources"])
            st.markdown("**Cost**")
            st.write(f"Optimised {fmt_inr(item['Optimised cost'])} · Baseline {fmt_inr(item['Baseline cost'])}")

elif page == "Claim Calculator":
    st.markdown('<div class="hero"><h1>Claim Calculator (₹)</h1><p>Interactive trip reimbursement estimator backed by PolicyPaisa rules — ₹0 AI spend</p></div>', unsafe_allow_html=True)
    left, right = st.columns([1.05, 1.25])
    with left:
        grade = st.selectbox("Employee Grade", ["A", "B", "C"], index=1)
        city_type = st.radio("City Type", ["metro", "non-metro"], horizontal=True)
        meals_amt = st.slider("Meals (per day, ₹)", 0, 2500, 800, 50)
        cab_amt = st.slider("Cab (per trip, ₹)", 0, 4000, 1100, 50)
        hotel_amt = st.slider("Hotel (per night, ₹)", 0, 12000, 4500, 100)
        mobile_amt = st.slider("Mobile & internet (per month, ₹)", 0, 4000, 1200, 50)

    facts = {"grade": grade, "city_type": city_type}
    calc_rows = []
    for topic, label, amt in [("meals", "Meals", meals_amt), ("cab", "Cab", cab_amt), ("hotel", "Hotel", hotel_amt), ("mobile", "Mobile", mobile_amt)]:
        r = rules.solve(topic, facts, amt, version)
        calc_rows.append({"Category": label, "Clause": r["clause"], "Limit (₹)": r["limit"], "Claimed (₹)": amt, "Eligible (₹)": r["eligible"], "Excess (₹)": r["excess"]})
    cdf = pd.DataFrame(calc_rows)
    tot_claimed = int(cdf["Claimed (₹)"].sum())
    tot_eligible = int(cdf["Eligible (₹)"].sum())
    tot_excess = int(cdf["Excess (₹)"].sum())
    pol = POLICY[version]

    with right:
        k1, k2, k3 = st.columns(3)
        with k1: kpi_card("Total claimed", f"₹{tot_claimed:,}", f"Grade {grade} · {city_type}")
        with k2: kpi_card("Eligible payout", f"₹{tot_eligible:,}", "Reimbursable under policy")
        with k3: kpi_card("Out of pocket", f"₹{tot_excess:,}", "Above policy limit")

        c_pie, c_bar = st.columns(2)
        with c_pie:
            pie_df = pd.DataFrame([{"Status": "Eligible (₹)", "Amount": tot_eligible}, {"Status": "Out of pocket (₹)", "Amount": tot_excess}])
            pie_df = pie_df[pie_df["Amount"] > 0]
            if not pie_df.empty:
                st.altair_chart(donut_chart(pie_df, "Status", "Amount", title="Payout vs Excess (₹)", colors=["#35d6c4", "#ef7d7d"]), use_container_width=True)
        with c_bar:
            long_c = cdf.melt(id_vars="Category", value_vars=["Eligible (₹)", "Excess (₹)"], var_name="Part", value_name="Rupees")
            bchart = alt.Chart(long_c).mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5).encode(
                x=alt.X("Category:N", title=None), y=alt.Y("Rupees:Q", title="₹"),
                color=alt.Color("Part:N", scale=alt.Scale(domain=["Eligible (₹)", "Excess (₹)"], range=["#35d6c4", "#ef7d7d"])),
                tooltip=["Category", "Part", alt.Tooltip("Rupees:Q", format=",")],
            ).properties(height=250, title="By expense category")
            st.altair_chart(chart_theme(bchart), use_container_width=True)

        st.dataframe(cdf, use_container_width=True, hide_index=True)
        receipt_req = any((r["Claimed (₹)"] > pol["receipt_above"]) or (r["Category"] == "Cab" and r["Claimed (₹)"] > 0) for r in calc_rows)
        st.info(f"Receipts: {'Required' if receipt_req else 'Not required'} · "
                f"Approval: {'Manager + Dept Head' if tot_claimed > pol['dept_head_above'] else 'Manager'} · "
                f"Submit within {pol['submit_within_days']} days · Payout in {pol['payout_working_days']} working days.")
        with st.expander("Submit this claim to HR"):
            emp_name = st.text_input("Employee name", value="Employee", key="calc_emp")
            emp_email = st.text_input("Employee email (for alerts)", value="", key="calc_email")
            emp_note = st.text_input("Note / exception reason", value="", key="calc_note")
            req_labels = []
            for r in calc_rows:
                if r["Claimed (₹)"] <= 0:
                    continue
                if r["Category"] == "Cab":
                    req_labels.append("Cab receipt (§3.1/§3.2)")
                elif r["Category"] == "Hotel":
                    req_labels.append("Hotel invoice (§4.1/§4.2)")
                elif r["Category"] == "Mobile":
                    req_labels.append("Mobile bill (§5.1)")
                elif r["Category"] == "Meals" and r["Claimed (₹)"] > pol["receipt_above"]:
                    req_labels.append(f"Meals receipt (> ₹{pol['receipt_above']:,}, §7.2)")
            if req_labels:
                st.caption("Required by policy: " + ", ".join(req_labels))
            else:
                st.caption(f"Receipts are optional unless an expense exceeds ₹{pol['receipt_above']:,} (§7.2).")
            receipt_files = st.file_uploader(
                "Upload required receipts (optional)",
                type=["pdf", "png", "jpg", "jpeg", "webp"],
                accept_multiple_files=True,
                key="calc_receipts",
            )
            if st.button("Submit claim to HR", type="primary", width="stretch"):
                summary = ", ".join(f"{r['Category']} ₹{r['Claimed (₹)']:,}" for r in calc_rows if r["Claimed (₹)"] > 0) or "No amounts"
                receipts_payload = [
                    {
                        "filename": f.name,
                        "content": f.getvalue(),
                        "content_type": getattr(f, "type", "") or "",
                        "category": "general",
                    }
                    for f in (receipt_files or [])
                ]
                try:
                    rec, hr_mail, emp_mail = hr_store.submit_claim_with_mail(
                        emp_name, grade, city_type, summary, tot_claimed, tot_eligible, tot_excess,
                        emp_note, version, employee_email=emp_email, receipts=receipts_payload,
                    )
                    rc_count = len(rec.get("receipts") or [])
                    suffix = f" with {rc_count} receipt(s)" if rc_count else ""
                    st.success(f"Submitted {rec['id']} to HR Portal{suffix}!")
                    for m in (hr_mail, emp_mail):
                        if m and m.get("status") == "failed":
                            st.warning(f"Email failed ({', '.join(m.get('to') or [])}): {m.get('reason')}")
                        elif m and m.get("status") == "not_sent":
                            st.info(f"Email queued in Outbox ({', '.join(m.get('to') or [])}): {m.get('reason')}")
                except ValueError as exc:
                    st.error(str(exc))

elif page == "HR Portal":
    st.markdown('<div class="hero"><h1>HR Portal</h1><p>Secure HR review: approve claims, reverse mistaken decisions via Pull Requests, publish Policy v3 &amp; send email alerts</p></div>', unsafe_allow_html=True)

    if not st.session_state.get("hr_authed"):
        lc1, lc2 = st.columns(2)
        with lc1:
            st.markdown("#### HR Portal Sign In")
            st.caption("Configured via `HR_USER` and `HR_PASSWORD` in `.env`.")
            with st.form("st_hr_login"):
                u_in = st.text_input("HR Username", value=config.HR_USER)
                p_in = st.text_input("HR Password", type="password", placeholder="Default: policypaisa-hr")
                if st.form_submit_button("Unlock HR Portal", type="primary", use_container_width=True):
                    if hmac.compare_digest(u_in.strip(), config.HR_USER) and hmac.compare_digest(p_in, config.HR_PASSWORD):
                        st.session_state["hr_authed"] = True
                        st.rerun()
                    else:
                        st.error("Invalid HR username or password.")
        with lc2:
            st.markdown("#### Mistaken Approval or Rejection? (Employee Appeal PR)")
            st.caption("Open a reversal Pull Request for HR to review without needing HR login.")
            with st.form("st_emp_appeal"):
                ap_cid = st.text_input("Claim ID", placeholder="e.g. CLM-1003")
                ap_to = st.selectbox("Requested status", ["pending", "approved", "needs_receipt"])
                ap_by = st.text_input("Your name / email", placeholder="Rohan Kapoor")
                ap_why = st.text_input("Reason", placeholder="Rejected by mistake; receipt attached")
                if st.form_submit_button("Open Mistake Reversal PR", use_container_width=True):
                    pr = hr_store.create_claim_pr(ap_cid.strip().upper(), ap_to, ap_why, requested_by=ap_by or "Employee")
                    if pr:
                        st.success(f"Opened {pr['id']} for HR review.")
                    else:
                        st.error("Claim ID not found.")
    else:
        top_l, top_r = st.columns([4, 1])
        top_l.caption(f"Signed in as **{config.HR_USER}**")
        if top_r.button("Lock / Sign out", use_container_width=True):
            st.session_state["hr_authed"] = False
            st.rerun()

        claims = hr_store.list_claims()
        prs = hr_store.list_prs()
        outbox = hr_store.list_outbox()
        open_prs = sum(1 for p in prs if p.get("status") == "open")
        status_counts = {k: 0 for k in ("pending", "approved", "needs_receipt", "rejected")}
        status_inr = {k: 0 for k in ("pending", "approved", "needs_receipt", "rejected")}
        for cl in claims:
            st_k = cl.get("status", "pending")
            if st_k in status_counts:
                status_counts[st_k] += 1
                status_inr[st_k] += int(cl.get("eligible") or cl.get("claimed") or 0)

        k1, k2, k3, k4 = st.columns(4)
        with k1: kpi_card("Pending review", str(status_counts["pending"]), f"₹{status_inr['pending']:,}")
        with k2: kpi_card("Approved", str(status_counts["approved"]), f"₹{status_inr['approved']:,}")
        with k3: kpi_card("Open PRs", str(open_prs), "Reversals & policy drafts")
        with k4: kpi_card("Active policy", config.ACTIVE_VERSION.upper(), "Custom HR v3 live" if "v3" in POLICY else "Standard v2")

        tab_app, tab_prs, tab_pol, tab_mail = st.tabs(["Approvals Queue", f"Pull Requests ({open_prs})", "Policy Editor (v3)", "Email & Outbox"])
        with tab_app:
            f_col1, f_col2 = st.columns([1, 2])
            with f_col1:
                f_status = st.selectbox("Filter status", ["all", "pending", "needs_receipt", "approved", "rejected"])
            with f_col2:
                f_text = st.text_input("Search claims", placeholder="Employee name, ID, expense...")
            filtered_claims = [c for c in claims if (f_status == "all" or c["status"] == f_status)
                               and (not f_text.strip() or f_text.lower() in (c["id"] + " " + c["employee"] + " " + c["summary"]).lower())]

            if filtered_claims:
                ids_f = [c["id"] for c in filtered_claims]
                if st.session_state.get("hr_selected_id") not in ids_f:
                    st.session_state["hr_selected_id"] = ids_f[0]

            q_left, q_right = st.columns([1.3, 1.1])
            with q_left:
                for c in filtered_claims:
                    dh = " · Dept Head required (§7.3)" if c.get("needs_dept_head") else ""
                    sel_tag = " · Viewing graph" if c["id"] == st.session_state.get("hr_selected_id") else ""
                    with st.expander(f"{c['id']} · {c['employee']} · ₹{c['eligible']:,} eligible ({c['status'].replace('_', ' ').title()}){sel_tag}", expanded=(c["id"] == st.session_state.get("hr_selected_id"))):
                        st.write(f"**Summary:** {c['summary']}  \n**Profile:** Grade {c['grade']} · {c['city_type']} · Policy {c['version']}{dh}")
                        st.write(f"**Claimed:** ₹{c['claimed']:,} · **Eligible:** ₹{c['eligible']:,} · **Excess:** ₹{c['excess']:,}")
                        if c.get("employee_email"): st.caption(f"Email: {c['employee_email']}")
                        if c.get("note"): st.caption(f"Employee note: {c['note']}")
                        attached_receipts = c.get("receipts") or []
                        if attached_receipts:
                            st.caption(f"Attached receipts ({len(attached_receipts)}):")
                            for r_meta in attached_receipts:
                                _, r_path = hr_store.get_claim_receipt(c["id"], r_meta["id"])
                                if r_path:
                                    st.download_button(
                                        f"Download {r_meta['filename']} ({r_meta.get('category', 'general')})",
                                        data=r_path.read_bytes(),
                                        file_name=r_meta["filename"],
                                        mime=r_meta.get("content_type") or "application/octet-stream",
                                        key=f"dl_{c['id']}_{r_meta['id']}",
                                        width="content",
                                    )
                        hr_note = st.text_input("HR note / reversal reason", value=c.get("hr_note", ""), key=f"hrn_{c['id']}")
                        b0, b1, b2, b3 = st.columns(4)
                        if b0.button("View graph", key=f"vg_{c['id']}", use_container_width=True):
                            st.session_state["hr_selected_id"] = c["id"]; st.rerun()
                        if b1.button("Approve", key=f"app_{c['id']}", type="primary", use_container_width=True):
                            hr_store.decide_claim(c["id"], "approved", hr_note); st.session_state["hr_selected_id"] = c["id"]; st.rerun()
                        if b2.button("Need receipt", key=f"rec_{c['id']}", use_container_width=True):
                            hr_store.decide_claim(c["id"], "needs_receipt", hr_note); st.session_state["hr_selected_id"] = c["id"]; st.rerun()
                        if b3.button("Reject", key=f"rej_{c['id']}", use_container_width=True):
                            hr_store.decide_claim(c["id"], "rejected", hr_note); st.session_state["hr_selected_id"] = c["id"]; st.rerun()
                        if c["status"] != "pending":
                            u1, u2 = st.columns(2)
                            if u1.button("Undo mistake (revert to pending)", key=f"undo_{c['id']}", use_container_width=True):
                                hr_store.undo_mistake_claim(c["id"], reason=hr_note or "Mistake approval/rejection reversed")
                                st.session_state["hr_selected_id"] = c["id"]; st.rerun()
                            if u2.button("Open reversal PR", key=f"opr_{c['id']}", use_container_width=True):
                                hr_store.create_claim_pr(c["id"], "pending", hr_note or "Mistake decision reversal", requested_by=config.HR_USER)
                                st.success(f"Opened reversal PR for {c['id']} (see Pull Requests tab).")
                if not filtered_claims:
                    st.info("No claims match this filter.")

            with q_right:
                sel_c = next((c for c in filtered_claims if c["id"] == st.session_state.get("hr_selected_id")), None)
                if sel_c:
                    st.markdown(f"#### {sel_c['employee']} ({sel_c['id']})")
                    parsed_items = []
                    for m in re.finditer(r"([A-Za-z][A-Za-z &/()-]{1,28}?)\s*(?:₹|rs\.?\s*|inr\s*)([\d,]+)", sel_c.get("summary", ""), re.I):
                        lbl = re.sub(r"^(?:and|for|on|\+|,)\s+", "", m.group(1), flags=re.I).strip()
                        val = int(m.group(2).replace(",", ""))
                        if lbl and val > 0:
                            parsed_items.append({"Item": lbl, "Rupees": val})
                    if parsed_items:
                        st.altair_chart(donut_chart(pd.DataFrame(parsed_items), "Item", "Rupees", title="Expense mix (₹)"), use_container_width=True)
                    el_df = pd.DataFrame([
                        {"Part": "Eligible payout", "Rupees": sel_c["eligible"]},
                        {"Part": "Out-of-pocket excess", "Rupees": sel_c["excess"]},
                    ])
                    el_df = el_df[el_df["Rupees"] > 0]
                    if not el_df.empty:
                        st.altair_chart(donut_chart(el_df, "Part", "Rupees", title="Eligible vs excess (₹)", colors=["#35d6c4", "#ef7d7d"]), use_container_width=True)
                    dept_th = POLICY.get(sel_c.get("version"), POLICY["v2"])["dept_head_above"]
                    cmp_df = pd.DataFrame([
                        {"Metric": "Claimed", "Rupees": sel_c["claimed"]},
                        {"Metric": "Eligible", "Rupees": sel_c["eligible"]},
                        {"Metric": "Excess", "Rupees": sel_c["excess"]},
                        {"Metric": "Dept head (§7.3)", "Rupees": dept_th},
                    ])
                    b_emp = alt.Chart(cmp_df).mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6).encode(
                        x=alt.X("Metric:N", title=None, sort=["Claimed", "Eligible", "Excess", "Dept head (§7.3)"]),
                        y=alt.Y("Rupees:Q", title="₹"),
                        color=alt.Color("Metric:N", scale=alt.Scale(domain=["Claimed", "Eligible", "Excess", "Dept head (§7.3)"], range=["#f2a33a", "#35d6c4", "#ef7d7d", "#6f8298"]), legend=None),
                        tooltip=["Metric", alt.Tooltip("Rupees:Q", format=",")],
                    ).properties(height=210, title="Claim vs policy threshold (₹)")
                    st.altair_chart(chart_theme(b_emp), use_container_width=True)
                    if sel_c.get("history"):
                        with st.expander("Decision & PR audit trail", expanded=False):
                            for h in reversed(sel_c["history"]):
                                st.write(f"- **{h['action']}** ({h['actor']}): `{h.get('from')}` → `{h['to']}` · {h['ts']}" + (f" ({h['note']})" if h.get("note") else ""))

                pie_hr = pd.DataFrame([
                    {"Status": "Pending", "Rupees": status_inr["pending"]},
                    {"Status": "Approved", "Rupees": status_inr["approved"]},
                    {"Status": "Needs receipt", "Rupees": status_inr["needs_receipt"]},
                    {"Status": "Rejected", "Rupees": status_inr["rejected"]},
                ])
                pie_hr = pie_hr[pie_hr["Rupees"] > 0]
                if not pie_hr.empty:
                    st.altair_chart(donut_chart(pie_hr, "Status", "Rupees", title="Overall queue by status (₹)", colors=["#f2a33a", "#35d6c4", "#70aef2", "#ef7d7d"]), use_container_width=True)

        with tab_prs:
            st.caption("Review mistaken claim reversals and proposed Policy v3 changes before merging live and sending email alerts.")
            if not prs:
                st.info("No Pull Requests yet.")
            for pr in prs:
                with st.expander(f"{pr['id']} · {pr['title']} ({pr['status'].upper()})", expanded=(pr["status"] == "open")):
                    st.write(f"**Type:** {pr['kind']} · **Requested by:** {pr.get('requested_by', 'HR')} · **Created:** {pr.get('created_at', '')}")
                    if pr.get("reason"): st.write(f"**Reason:** {pr['reason']}")
                    for df_line in pr.get("diffs", []):
                        st.write(f"- {df_line}")
                    if pr["status"] == "open":
                        pr_note = st.text_input("Review note", key=f"prn_{pr['id']}")
                        p1, p2 = st.columns(2)
                        if p1.button("Merge PR & Notify", key=f"mrg_{pr['id']}", type="primary", use_container_width=True):
                            hr_store.merge_pr(pr["id"], reviewer=config.HR_USER, note=pr_note)
                            if pr["kind"] == "policy_change":
                                st.session_state.pop("key", None)
                            st.rerun()
                        if p2.button("Close PR", key=f"cls_{pr['id']}", use_container_width=True):
                            hr_store.close_pr(pr["id"], reviewer=config.HR_USER, note=pr_note)
                            st.rerun()

        with tab_pol:
            draft = hr_store.policy_draft()
            with st.form("hr_policy_form"):
                st.caption("Publish directly or open a Policy PR for review. Publishing updates Policy v3, clears cache, and sends email alerts.")
                c1, c2 = st.columns(2)
                with c1:
                    mA = st.number_input("Meals Grade A (₹/day)", min_value=0, value=int(draft["meals_per_day"]["A"]))
                    mB = st.number_input("Meals Grade B (₹/day)", min_value=0, value=int(draft["meals_per_day"]["B"]))
                    mC = st.number_input("Meals Grade C (₹/day)", min_value=0, value=int(draft["meals_per_day"]["C"]))
                    cmA = st.number_input("Cab Metro Grade A (₹/trip)", min_value=0, value=int(draft["cab_per_trip"]["metro"]["A"]))
                    cmB = st.number_input("Cab Metro Grade B (₹/trip)", min_value=0, value=int(draft["cab_per_trip"]["metro"]["B"]))
                    cmC = st.number_input("Cab Metro Grade C (₹/trip)", min_value=0, value=int(draft["cab_per_trip"]["metro"]["C"]))
                with c2:
                    hmA = st.number_input("Hotel Metro Grade A (₹/night)", min_value=0, value=int(draft["hotel_per_night"]["metro"]["A"]))
                    hmB = st.number_input("Hotel Metro Grade B (₹/night)", min_value=0, value=int(draft["hotel_per_night"]["metro"]["B"]))
                    hmC = st.number_input("Hotel Metro Grade C (₹/night)", min_value=0, value=int(draft["hotel_per_night"]["metro"]["C"]))
                    dept_abv = st.number_input("Dept head approval above (₹)", min_value=0, value=int(draft["dept_head_above"]))
                    rec_abv = st.number_input("Receipt required above (₹)", min_value=0, value=int(draft["receipt_above"]))
                    sub_days = st.number_input("Submit within (days)", min_value=1, value=int(draft["submit_within_days"]))
                pol_reason = st.text_input("Change reason / PR title", value="Policy v3 limit update")
                pb1, pb2 = st.columns(2)
                pub = pb1.form_submit_button("Publish Policy v3 & Notify", type="primary", use_container_width=True)
                open_pol_pr = pb2.form_submit_button("Open Policy PR (for review)", use_container_width=True)
                patch = {
                    "meals_per_day": {"A": mA, "B": mB, "C": mC},
                    "cab_per_trip": {"metro": {"A": cmA, "B": cmB, "C": cmC}},
                    "hotel_per_night": {"metro": {"A": hmA, "B": hmB, "C": hmC}},
                    "dept_head_above": dept_abv, "receipt_above": rec_abv, "submit_within_days": sub_days,
                }
                if pub:
                    hr_store.publish_policy_v3(patch, notify=True)
                    st.session_state.pop("key", None)
                    st.success("Policy v3 published, cache cleared, and notification recorded!")
                    st.rerun()
                if open_pol_pr:
                    pr = hr_store.create_policy_pr(patch, pol_reason, requested_by=config.HR_USER)
                    st.success(f"Opened {pr['id']}! Review & merge it in the Pull Requests tab.")
            if "v3" in POLICY and st.button("Revert to Policy v2"):
                hr_store.reset_policy_v3(notify=True)
                st.session_state.pop("key", None)
                st.rerun()

        with tab_mail:
            ec1, ec2 = st.columns(2)
            with ec1:
                st.markdown("#### Email Delivery Settings")
                st.caption(f"Active transport: `{notifier.active_transport()}` (use HTTPS Webhook / Brevo / Resend on cloud hosts that block SMTP).")
                with st.form("st_smtp_form"):
                    s_webhook = st.text_input("HTTPS Webhook URL (e.g. Google Apps Script /exec)", value=config.EMAIL_WEBHOOK_URL)
                    s_brevo = st.text_input("Brevo API Key (HTTPS)", type="password")
                    s_resend = st.text_input("Resend API Key (HTTPS)", type="password")
                    s_host = st.text_input("SMTP Host", value=config.SMTP_HOST, placeholder="smtp.gmail.com")
                    s_port = st.number_input("SMTP Port", min_value=1, value=int(config.SMTP_PORT))
                    s_user = st.text_input("SMTP Username", value=config.SMTP_USER)
                    s_pass = st.text_input("SMTP Password / App Password", type="password")
                    s_from = st.text_input("From Address", value=config.SMTP_FROM)
                    s_not = st.text_input("HR & Policy Notify Emails", value=config.HR_NOTIFY_EMAILS)
                    s_test = st.text_input("Send Test Email To (optional)")
                    if st.form_submit_button("Save Email Settings", type="primary"):
                        config.apply_email_settings(
                            s_host, s_port, s_user, s_pass, s_from, s_not,
                            webhook_url=s_webhook, brevo_api_key=s_brevo, resend_api_key=s_resend,
                        )
                        if s_test.strip():
                            tr = notifier.send_email([s_test.strip()], "[PolicyPaisa] Email Test", "Email notifications are active.")
                            st.info(f"Test status: {tr['status']} ({tr['reason']})")
                        else:
                            st.success("Email settings saved.")
            with ec2:
                st.markdown(f"#### Notification Outbox ({len(outbox)})")
                if not outbox:
                    st.info("No notifications yet.")
                for m in outbox:
                    st.markdown(f"**{m['subject']}** · `{m['status']}`  \nTo: `{', '.join(m.get('to', [])) or 'none'}` · {m.get('ts', '')}  \n_{m.get('reason', '')}_")
                    if m.get("mailto"):
                        st.markdown(f"[Open in Mail App]({m['mailto']})")
                    st.divider()

elif page == "Cost Analytics":
    st.markdown("<div class=\"hero\"><h1>Cost Analytics (₹)</h1><p>Ledger categories, pie charts, scale projections and baseline/optimised query economics in Rupees</p></div>", unsafe_allow_html=True)
    if report_is_mock and config.LLM_PROVIDER != "mock":
        st.warning(f"Saved {split.upper()} report was generated under mock mode. Click below to run the live evaluation with {config.SMALL_MODEL} / {config.LARGE_MODEL} and save real results.")
    rc0, rc1, rc2 = st.columns([0.8, 1.1, 1.1])
    eval_limit = rc0.selectbox("Conversations", [10, 20, 0], format_func=lambda x: f"{x} (fast)" if x == 10 else ("All" if x == 0 else str(x)))
    if rc1.button(f"Run live {split.upper()} (baseline vs full)", type="primary", use_container_width=True):
        with st.spinner("Running baseline vs full on live model..."):
            prev_t = config.REQUEST_TIMEOUT; config.REQUEST_TIMEOUT = min(prev_t, 20.0)
            try:
                evalkit.run_and_save(split, only=["baseline", "full"], version="v2", emb=bot.embedder, limit=eval_limit or None)
            finally:
                config.REQUEST_TIMEOUT = prev_t
        st.rerun()
    if rc2.button(f"Run full 7-config {split.upper()} ablation", use_container_width=True):
        with st.spinner("Running all 7 configurations on live model..."):
            prev_t = config.REQUEST_TIMEOUT; config.REQUEST_TIMEOUT = min(prev_t, 20.0)
            try:
                evalkit.run_and_save(split, only=None, version="v2", emb=bot.embedder, limit=eval_limit or None)
            finally:
                config.REQUEST_TIMEOUT = prev_t
        st.rerun()

    if not df.empty:
        base_r = df[df["config"] == "baseline"]
        full_r = df[df["config"] == "full"]
        if not base_r.empty and not full_r.empty:
            st.markdown("#### Interactive monthly Rupee simulator")
            monthly_q = st.slider("Monthly conversations", 1000, 100000, 10000, 1000)
            b_mo = float(base_r["var_cost_per_conv"].iloc[0]) * monthly_q
            o_mo = float(full_r["var_cost_per_conv"].iloc[0]) * monthly_q
            s_mo = max(0.0, b_mo - o_mo)
            s1, s2, s3, s4 = st.columns(4)
            with s1: kpi_card("Baseline / month", fmt_inr(b_mo), f"{monthly_q:,} conversations")
            with s2: kpi_card("Optimised / month", fmt_inr(o_mo), f"1 USD = ₹{inr_rate:g}")
            with s3: kpi_card("Saved / month", fmt_inr(s_mo), "Variable cost reduction")
            with s4: kpi_card("Saved / year", fmt_inr(s_mo * 12), "12-month projection")

    filter_col, export_col = st.columns([3, 1])
    with filter_col:
        configs = st.multiselect("Configurations", df["config"].tolist() if not df.empty else [], default=["baseline", "full"] if not df.empty else [])
    filtered = filter_evaluation(df, configs)
    with export_col:
        if not filtered.empty:
            st.download_button("Export CSV", filtered.to_csv(index=False).encode("utf-8"), f"policypaisa_{split}_evaluation.csv", "text/csv", use_container_width=True)

    a, b = st.columns(2)
    with a:
        st.markdown("#### Cost by configuration (₹)")
        if filtered.empty:
            st.info("Select at least one configuration.")
        else:
            mode = st.segmented_control("Ledger view", ["Variable", "Fully loaded"], default="Variable")
            field = "var_cost_per_conv" if mode == "Variable" else "total_cost_per_conv"
            f_inr = filtered.copy()
            f_inr["cost_inr"] = f_inr[field] * inr_rate
            chart = alt.Chart(f_inr).mark_bar(cornerRadiusTopLeft=7, cornerRadiusTopRight=7).encode(
                x=alt.X("config:N", title="Configuration"), y=alt.Y("cost_inr:Q", title="₹ per conversation"),
                color=alt.Color("config:N", scale=alt.Scale(scheme="tealblues"), legend=None),
                tooltip=["config", alt.Tooltip("cost_inr:Q", title="₹ / conv", format=",.4f")],
            )
            st.altair_chart(chart_theme(chart), use_container_width=True)

    with b:
        st.markdown("#### Cost breakdown pie chart (₹)")
        if breakdown.empty:
            st.info("No cost breakdown table was found in the existing report.")
        else:
            pie_choice = st.segmented_control("Breakdown slice", ["Optimised", "Baseline"], default="Optimised")
            col_pick = "optimised" if pie_choice == "Optimised" else "baseline"
            pie_df = breakdown[breakdown[col_pick] > 0][["category", col_pick]].copy()
            pie_df["category"] = pie_df["category"].str.replace("_", " ").str.title()
            pie_df["Cost (₹)"] = pie_df[col_pick] * inr_rate
            st.altair_chart(donut_chart(pie_df, "category", "Cost (₹)"), use_container_width=True)

    b2_left, b2_right = st.columns(2)
    with b2_left:
        st.markdown("#### Cost breakdown: baseline vs optimised (₹)")
        if breakdown.empty:
            st.info("No cost breakdown table was found in the existing report.")
        else:
            long = breakdown.melt(id_vars="category", var_name="Mode", value_name="Cost")
            long["Mode"] = long["Mode"].replace({"baseline":"Baseline", "optimised":"Optimised"})
            long["Cost_INR"] = long["Cost"] * inr_rate
            chart = alt.Chart(long).mark_bar().encode(
                x=alt.X("Mode:N", title=None), y=alt.Y("Cost_INR:Q", title="₹ per conversation"),
                column=alt.Column("category:N", title=None, header=alt.Header(labelAngle=-45, labelFontSize=9)),
                color=alt.Color("Mode:N", scale=alt.Scale(domain=["Baseline", "Optimised"], range=["#6f8298", "#35d6c4"]), legend=None),
                tooltip=["category", "Mode", alt.Tooltip("Cost_INR:Q", title="₹ / conv", format=",.4f")],
            ).properties(height=250)
            st.altair_chart(chart_theme(chart), use_container_width=True)

    with b2_right:
        st.markdown("#### Accuracy vs Variable Cost (₹)")
        if df.empty:
            st.info("No evaluation data available.")
        else:
            ac = df.copy()
            ac["cost_inr"] = ac["var_cost_per_conv"] * inr_rate
            ac["acc_pct"] = ac["answer_acc"] * 100
            sc = alt.Chart(ac).mark_circle(size=140).encode(
                x=alt.X("cost_inr:Q", title="Variable cost (₹ / conv)"),
                y=alt.Y("acc_pct:Q", title="Answer accuracy (%)", scale=alt.Scale(domain=[0, 100])),
                color=alt.Color("config:N", title="Config"),
                tooltip=["config", alt.Tooltip("cost_inr:Q", title="₹ / conv", format=",.4f"), alt.Tooltip("acc_pct:Q", title="Accuracy %", format=".1f")],
            )
            st.altair_chart(chart_theme(sc), use_container_width=True)

    c, d = st.columns(2)
    with c:
        st.markdown("#### Cache hits")
        if df.empty:
            st.info("No evaluation data available.")
        else:
            chart = alt.Chart(df).mark_bar(color="#35d6c4").encode(
                x=alt.X("config:N", title="Configuration"), y=alt.Y("cache_hits:Q", title="Observed cache hits"),
                tooltip=["config", "cache_hits"],
            )
            st.altair_chart(chart_theme(chart), use_container_width=True)
    with d:
        st.markdown("#### Model call volume")
        if df.empty:
            st.info("No evaluation data available.")
        else:
            chart = alt.Chart(df).mark_line(point=True, strokeWidth=3, color="#70aef2").encode(
                x=alt.X("config:N", title="Configuration"), y=alt.Y("llm_calls:Q", title="LLM calls"),
                tooltip=["config", "llm_calls"],
            )
            st.altair_chart(chart_theme(chart), use_container_width=True)

    st.markdown("#### Query-level details (₹)")
    if query_log:
        query_df = pd.DataFrame(query_log)
        selected_query = st.selectbox("Choose live query", query_df.index, format_func=lambda i: query_df.at[i, "Question"][:70])
        row = query_df.loc[selected_query]
        l, r = st.columns(2)
        with l:
            st.markdown("**Answer**")
            st.write(row["Answer"])
            st.markdown("**Sources**")
            st.write(row["Sources"])
        with r:
            st.markdown("**Ledger (₹)**")
            st.write(f"Optimised: {fmt_inr(row['Optimised cost'])}")
            st.write(f"Baseline: {fmt_inr(row['Baseline cost'])}")
            st.write(f"Route: {row['Route']}")
            st.write(f"Model tier: {row['Model tier']}")
        export_q = query_df.copy()
        export_q["Optimised (₹)"] = export_q["Optimised cost"] * inr_rate
        export_q["Baseline (₹)"] = export_q["Baseline cost"] * inr_rate
        st.download_button("Export live query ledger", export_q.to_csv(index=False).encode("utf-8"), "policypaisa_live_queries.csv", "text/csv")
    else:
        st.info("No live queries yet. Use AI Assistant to record real per-query cost ledger details.")

elif page == "Quality Lab":
    st.markdown("<div class=\"hero\"><h1>Quality Lab</h1><p>Policy-grounded evaluation with explicit mock and synthetic-data warnings</p></div>", unsafe_allow_html=True)

    q1, q2, q3, q4 = st.columns(4)
    base_row = df[df["config"] == "baseline"] if not df.empty else pd.DataFrame()
    full_row = df[df["config"] == "full"] if not df.empty else pd.DataFrame()
    with q1:
        kpi_card("Baseline accuracy", f"{100*base_row['answer_acc'].iloc[0]:.1f}%" if not base_row.empty else "n/a", "Mock evaluation · not reportable")
    with q2:
        kpi_card("Optimised accuracy", f"{100*full_row['answer_acc'].iloc[0]:.1f}%" if not full_row.empty else "n/a", "Mock evaluation · not reportable")
    with q3:
        kpi_card("Baseline success", f"{100*base_row['conv_success'].iloc[0]:.1f}%" if not base_row.empty else "n/a", "Synthetic conversations")
    with q4:
        kpi_card("Optimised success", f"{100*full_row['conv_success'].iloc[0]:.1f}%" if not full_row.empty else "n/a", "Synthetic conversations")

    left, right = st.columns([1.35, 1])
    with left:
        st.markdown("#### Baseline vs optimised quality")
        if df.empty:
            st.info("No evaluation results found.")
        else:
            quality = df[["config", "answer_acc", "conv_success"]].melt(id_vars="config", var_name="Metric", value_name="Score")
            quality["Score"] *= 100
            quality["Metric"] = quality["Metric"].replace({"answer_acc":"Answer accuracy", "conv_success":"Conversation success"})
            chart = alt.Chart(quality).mark_bar().encode(
                x=alt.X("config:N", title="Configuration"), y=alt.Y("Score:Q", title="Percent", scale=alt.Scale(domain=[0,100])),
                color=alt.Color("Metric:N", scale=alt.Scale(range=["#35d6c4", "#70aef2"])),
                column=alt.Column("Metric:N", title=None), tooltip=["config", "Metric", alt.Tooltip("Score:Q", format=".1f")],
            ).properties(height=260)
            st.altair_chart(chart_theme(chart), use_container_width=True)

    with right:
        st.markdown("#### Cache safety")
        if cache_safety.empty:
            st.info("Cache safety details were not found in the report.")
        else:
            cs_view = st.segmented_control("Safety chart", ["Wrong reuses bar", "Outcome pie"], default="Outcome pie", label_visibility="collapsed")
            if cs_view == "Outcome pie":
                g_row = cache_safety[cache_safety["cache"] == "guarded"]
                n_row = cache_safety[cache_safety["cache"] == "naive"]
                pie_cs = pd.DataFrame([
                    {"Outcome": "Guarded right", "Pairs": int(g_row["correct"].iloc[0]) if not g_row.empty else 0},
                    {"Outcome": "Naive wrong reuse", "Pairs": int(n_row["wrong_reuses"].iloc[0]) if not n_row.empty else 0},
                    {"Outcome": "Guarded missed", "Pairs": int(g_row["missed_reuses"].iloc[0]) if not g_row.empty else 0},
                ])
                pie_cs = pie_cs[pie_cs["Pairs"] > 0]
                st.altair_chart(donut_chart(pie_cs, "Outcome", "Pairs", colors=["#35d6c4", "#ef7d7d", "#f2a33a"]), use_container_width=True)
            else:
                chart = alt.Chart(cache_safety).mark_bar().encode(
                    x=alt.X("cache:N", title="Cache"), y=alt.Y("wrong_reuses:Q", title="Wrong reuses"),
                    color=alt.Color("cache:N", scale=alt.Scale(domain=["guarded", "naive"], range=["#35d6c4", "#ef7d7d"]), legend=None),
                    tooltip=["cache", "wrong_reuses", "missed_reuses", "correct"],
                )
                st.altair_chart(chart_theme(chart), use_container_width=True)

    st.markdown("#### Retrieval and failed-answer inspection")
    st.caption("Retrieval relevance is not stored as a per-turn score in the existing CSV. The following is an explicit availability view, not a fabricated metric.")
    inspect_col, detail_col = st.columns([1, 2])
    with inspect_col:
        st.metric("Configured optimised retrieval", "Top 3", "Compared with baseline Top 10")
        st.metric("Synthetic conversations", len(conversations))
        st.metric("Per-turn failure labels", "Unavailable", "CSV stores aggregate metrics only")
    with detail_col:
        st.markdown("**Existing aggregate results**")
        if not df.empty:
            st.dataframe(df[["config", "answer_acc", "acc_delta_pts", "conv_success", "cache_hits", "llm_calls"]].rename(columns={
                "config":"Configuration", "answer_acc":"Answer accuracy", "acc_delta_pts":"Accuracy delta (points)",
                "conv_success":"Conversation success", "cache_hits":"Cache hits", "llm_calls":"LLM calls"
            }), use_container_width=True, hide_index=True)

elif page == "Policy Library":
    st.markdown("<div class=\"hero\"><h1>Policy Library</h1><p>Browse the effective policy, clauses and retrieved sources</p></div>", unsafe_allow_html=True)

    lib_col, source_col = st.columns([1.45, 1])
    with lib_col:
        search = st.text_input("Search policy content", placeholder="Try receipts, hotel, metro, flight")
        policy_clauses = clauses(version)
        if search:
            needle = search.strip().lower()
            policy_clauses = [c for c in policy_clauses if needle in " ".join(c).lower()]

        st.markdown(f"<span class=\"soft-label\">Policy {version} · {len(policy_clauses)} clauses</span>", unsafe_allow_html=True)
        if not policy_clauses:
            st.info("No policy clauses match this search.")
        for cid, title, text in policy_clauses:
            with st.expander(f"{cid}  {title}", expanded=False):
                st.markdown(f'<div class="policy-clause">{html.escape(text)}</div>', unsafe_allow_html=True)

    with source_col:
        st.markdown("#### Retrieved by live assistant")
        if query_log:
            source_options = list(range(len(query_log)))
            source_index = st.selectbox("Query", source_options, format_func=lambda i: query_log[i]["Question"][:55])
            sources = query_log[source_index]["Sources"]
            st.write("**Relevant clauses:** " + sources)
            st.write("**Answer:**")
            st.write(query_log[source_index]["Answer"])
        else:
            st.info("Run a question in AI Assistant to see which policy sections were retrieved.")

        st.markdown("#### Policy version data")
        md = "\n".join(f"## {cid} {title}\n{text}" for cid, title, text in clauses(version))
        st.download_button("Download policy Markdown", md.encode("utf-8"), f"reimbursement_policy_{version}.md", "text/markdown", use_container_width=True)

elif page == "Admin Settings":
    st.markdown('<div class="hero"><h1>Admin Settings</h1><p>Protected system configuration for LLM providers, API keys, model tiers, token prices, and currency rate</p></div>', unsafe_allow_html=True)
    if not st.session_state.get("admin_authed"):
        st.markdown("#### Admin Sign In Required")
        st.caption("Configured via `ADMIN_USER` and `ADMIN_PASSWORD` in `.env`.")
        with st.form("st_admin_login"):
            au = st.text_input("Admin Username", value=config.ADMIN_USER)
            ap = st.text_input("Admin Password", type="password", placeholder="Default: policypaisa-admin")
            if st.form_submit_button("Unlock Settings", type="primary"):
                if hmac.compare_digest(au.strip(), config.ADMIN_USER) and hmac.compare_digest(ap, config.ADMIN_PASSWORD):
                    st.session_state["admin_authed"] = True
                    st.rerun()
                else:
                    st.error("Invalid Admin username or password.")
    else:
        al, ar = st.columns([4, 1])
        al.caption(f"Signed in as **{config.ADMIN_USER}**")
        if ar.button("Lock / Sign out", key="adm_lock", use_container_width=True):
            st.session_state["admin_authed"] = False
            st.rerun()

        prov_opts = ["mock"] + list(config.PROVIDERS.keys())
        cur_idx = prov_opts.index(config.LLM_PROVIDER) if config.LLM_PROVIDER in prov_opts else 0
        with st.form("st_admin_settings"):
            c1, c2 = st.columns(2)
            with c1:
                prov = st.selectbox("Provider", prov_opts, index=cur_idx)
                base_url = st.text_input("Base URL", value=config.LLM_BASE_URL)
                api_key = st.text_input("API Key (leave blank to keep existing)", type="password")
                small_m = st.text_input("Small model", value=config.SMALL_MODEL)
                large_m = st.text_input("Large model", value=config.LARGE_MODEL)
            with c2:
                s_in = st.number_input("Small price in ($ / 1M)", min_value=0.0, value=float(config.PRICES["small"]["in"]), step=0.05)
                s_out = st.number_input("Small price out ($ / 1M)", min_value=0.0, value=float(config.PRICES["small"]["out"]), step=0.05)
                l_in = st.number_input("Large price in ($ / 1M)", min_value=0.0, value=float(config.PRICES["large"]["in"]), step=0.05)
                l_out = st.number_input("Large price out ($ / 1M)", min_value=0.0, value=float(config.PRICES["large"]["out"]), step=0.05)
                fx = st.number_input("Display currency rate (₹ per 1 USD)", min_value=1.0, value=float(config.USD_TO_INR), step=0.5)
            b_save, b_test = st.columns(2)
            saved = b_save.form_submit_button("Save Settings & Clear Cache", type="primary", use_container_width=True)
            tested = b_test.form_submit_button("Test Connection", use_container_width=True)
            if saved or tested:
                config.apply_settings(
                    provider=prov,
                    base_url=base_url or None,
                    api_key=api_key or None,
                    small=small_m,
                    large=large_m,
                    prices={"small": {"in": s_in, "out": s_out}, "large": {"in": l_in, "out": l_out}},
                    usd_to_inr=fx,
                )
                st.session_state.pop("key", None)
                st.success("Settings saved in server memory.")
                if tested:
                    st.json(llm.test_connection())
