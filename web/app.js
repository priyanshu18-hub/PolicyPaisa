/* PolicyPaisa web UI — vanilla JS, no build step, no external requests. */
(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = n => "₹" + Number(n).toLocaleString("en-IN");
const inrCost = u => {
  const r = Number(u || 0) * (S.inrRate || 85);
  if (r === 0) return "₹0";
  if (r < 0.0001) return "<₹0.0001";
  if (r < 0.01) return "₹" + r.toFixed(4).replace(/0+$/, "");
  if (r < 1) return "₹" + r.toFixed(3);
  if (r < 100) return "₹" + r.toFixed(2);
  return "₹" + r.toLocaleString("en-IN", { maximumFractionDigits: 2 });
};
const usd = inrCost;
const store = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch {} } };
const api = async (path, body, method) => {
  const headers = {};
  if (S.hrToken) headers["X-HR-Token"] = S.hrToken;
  if (S.adminToken) headers["X-Admin-Token"] = S.adminToken;
  if (S.empToken) headers["X-Employee-Token"] = S.empToken;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch("/api/" + path, body !== undefined ? { method: method || "POST", headers, body: JSON.stringify(body) } : { headers });
  let d = null; try { d = await r.json(); } catch {}
  if (!r.ok) {
    if (r.status === 401 && path.startsWith("hr") && !path.endsWith("login")) {
      S.hrToken = ""; try { sessionStorage.removeItem("pp-hr-tok"); } catch {}
    }
    if (r.status === 401 && (path === "settings" || path === "models" || path === "test-connection")) {
      S.adminToken = ""; try { sessionStorage.removeItem("pp-adm-tok"); } catch {}
    }
    throw new Error((d && (d.detail || d.message)) || `Request failed (${r.status})`);
  }
  return d;
};
const toast = (m, ms = 2600) => { const t = document.createElement("div"); t.className = "toast"; t.textContent = m; $("#toasts").append(t); setTimeout(() => t.remove(), ms); };

const S = { sid: Math.random().toString(36).slice(2) + Date.now().toString(36), turns: [], busy: false, status: null, sel: -1, inrRate: 85,
  flags: { state: true, trim: true, cache: true, routing: true, rules: true }, version: null, split: "test", policy: null, pv: null,
  hrTab: "approvals", hrFilter: "all", hrQuery: "", hrData: null, hrSelectedId: null,
  hrToken: (() => { try { return sessionStorage.getItem("pp-hr-tok") || ""; } catch { return ""; } })(),
  adminToken: (() => { try { return sessionStorage.getItem("pp-adm-tok") || ""; } catch { return ""; } })(),
  empToken: (() => { try { return sessionStorage.getItem("pp-emp-tok") || ""; } catch { return ""; } })(),
  empUser: (() => { try { return JSON.parse(sessionStorage.getItem("pp-emp-user") || "null"); } catch { return null; } })(),
  lastCalc: null };

/* ---------------------------------------------------------------- theme + tabs */
function setTheme(t) { document.documentElement.dataset.theme = t; store.set("pp-theme", t); }
setTheme(store.get("pp-theme", matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
const toggleTheme = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
if ($("#themebtn")) $("#themebtn").onclick = toggleTheme;
if ($("#gate-theme")) $("#gate-theme").onclick = toggleTheme;

function showGateView(which) {
  $("#gate-landing").classList.toggle("hide", which !== "landing");
  $("#gate-login").classList.toggle("hide", which !== "login");
}

function applyAuthGate() {
  const signedIn = Boolean(S.empToken);
  $("#gate").classList.toggle("hide", signedIn);
  $(".app").classList.toggle("hide", !signedIn);
  if (signedIn && $("#userpill")) {
    const u = S.empUser || {};
    const label = u.role === "guest" ? "Guest (Judge)" : (u.name || u.user || "Employee");
    $("#userpill").innerHTML = `<span class="dot"></span>${esc(label)}`;
    $("#userpill").className = "pill hide-sm " + (u.role === "guest" ? "mock" : "live");
  }
}

function saveEmpSession(res) {
  S.empToken = res.token;
  S.empUser = { user: res.user, role: res.role, name: res.name, email: res.email };
  try {
    sessionStorage.setItem("pp-emp-tok", res.token);
    sessionStorage.setItem("pp-emp-user", JSON.stringify(S.empUser));
  } catch {}
  applyAuthGate();
  tab("home");
}

async function signInAsGuest() {
  try {
    const res = await api("employee/guest", {});
    saveEmpSession(res);
    toast("Signed in as Guest (Judge)");
  } catch (e) { toast(e.message, 4000); }
}

if ($("#gate-go-login")) $("#gate-go-login").onclick = () => showGateView("login");
if ($("#gate-go-login-top")) $("#gate-go-login-top").onclick = () => showGateView("login");
if ($("#gate-back")) $("#gate-back").onclick = () => showGateView("landing");
if ($("#gate-guest-top")) $("#gate-guest-top").onclick = signInAsGuest;
if ($("#gate-guest-hero")) $("#gate-guest-hero").onclick = signInAsGuest;
if ($("#gate-guest-login")) $("#gate-guest-login").onclick = signInAsGuest;
if ($("#emp-login-form")) $("#emp-login-form").onsubmit = async e => {
  e.preventDefault();
  $("#emp-login-err").innerHTML = "";
  try {
    const res = await api("employee/login", {
      username: $("#emp-lu").value,
      password: $("#emp-lp").value,
      name: $("#emp-lname").value,
      email: $("#emp-lemail").value,
    });
    saveEmpSession(res);
    toast(`Signed in as ${res.name || res.user}`);
  } catch (err) {
    $("#emp-login-err").innerHTML = `<div class="banner">${esc(err.message)}</div>`;
  }
};
if ($("#emp-logout")) $("#emp-logout").onclick = async () => {
  await api("employee/logout", {}).catch(() => {});
  S.empToken = ""; S.empUser = null;
  try { sessionStorage.removeItem("pp-emp-tok"); sessionStorage.removeItem("pp-emp-user"); } catch {}
  showGateView("landing");
  applyAuthGate();
  toast("Signed out");
};
function tab(name) {
  $$("nav.tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$(".view").forEach(v => v.classList.toggle("on", v.id === "v-" + name));
  if (name === "home") revealVisibleHome();
  if (name === "calc") fillCalc();
  if (name === "hr") loadHR();
  if (name === "analytics") loadAnalytics();
  if (name === "policy") loadPolicy();
  if (name === "settings") fillSettings();
  if (name === "cache") fillCacheLab();
}
$$("nav.tabs button").forEach(b => b.onclick = () => tab(b.dataset.tab));
$("#sidetoggle").onclick = () => $("#side").classList.toggle("open");

/* ---------------------------------------------------------------- status */
async function refreshStatus() {
  const st = await api("status"); S.status = st;
  if (st.usd_to_inr) S.inrRate = Number(st.usd_to_inr);
  if (!S.version) S.version = st.active_version;
  const sel = $("#ver"); sel.innerHTML = st.versions.map(v => `<option value="${v}">Policy ${v}</option>`).join(""); sel.value = S.version;
  const p = $("#modepill");
  p.className = "pill hide-sm " + (st.mock ? "mock" : "live");
  p.innerHTML = `<span class="dot"></span>${st.mock ? "Demo mode · mock model" : esc(st.provider_label) + " · live"}`;
  p.title = st.mock ? "Answers come from the offline simulator. Add an API key in Settings to use a real model." : "Using " + st.small_model + " / " + st.large_model;
  renderToggles();
  return st;
}
$("#ver").onchange = e => { S.version = e.target.value; toast("Policy " + S.version + " active for new answers"); };

/* ---------------------------------------------------------------- chat rendering */
const SUGGESTED = [
  ["Cab limit", "How much can I claim for a cab ride?"], ["Hotel stay", "What is the hotel limit per night?"],
  ["Meals while travelling", "How much can I spend on meals per day?"], ["Flights", "Can I fly business class?"],
  ["Claim deadline", "How long do I have to submit a claim?"], ["Not covered", "Can I claim alcohol or my spouse's flight?"]];
const DEMO = ["How much can I claim for a cab ride?", "Grade B", "Metro city", "My cab ride was ₹1,450. Am I covered?", "What about a hotel?", "How long do I have to submit?", "Cab limit for a grade B employee in a metro?"];

function renderEmpty() {
  $("#msgs").innerHTML = `<div class="hero">
    <h1>Ask once. Get the exact limit, with the clause.</h1>
    <p>PolicyPaisa answers reimbursement questions from your company policy and shows what each answer cost. Limits come from rules, not guesses, and every answer cites its clause.</p>
    <div class="row"><button class="btn primary" id="demobtn">▶ Watch a 30-second demo</button><span class="muted" style="font-size:13px">or pick a question:</span></div>
    <div class="cards">${SUGGESTED.map(([t, q]) => `<button class="card-btn" data-q="${esc(q)}"><b>${esc(t)}</b><span>${esc(q)}</span></button>`).join("")}</div>
    <div class="promise">
      <div><b>Grounded</b>Numbers are computed from policy rules and checked before they reach you.</div>
      <div><b>Transparent</b>See every step, its time, and its cost in the side panel.</div>
      <div><b>Frugal</b>Rule-based questions, a guarded cache and a small model avoid most model spend.</div></div></div>`;
  $$(".card-btn").forEach(b => b.onclick = () => send(b.dataset.q));
  $("#demobtn").onclick = playDemo;
  $("#quick").innerHTML = "";
}
const scroll = () => { const t = $("#thread"); t.scrollTop = t.scrollHeight; };

function linkClauses(text) { return esc(text).replace(/§\d+\.\d+/g, m => `<button type="button" class="clause-link" data-clause="${m}">${m}</button>`); }
function addUser(text) { $("#msgs").insertAdjacentHTML("beforeend", `<div class="msg user"><div class="bubble">${esc(text)}</div></div>`); scroll(); }
function addTyping() { $("#msgs").insertAdjacentHTML("beforeend", `<div class="msg bot" id="typing"><div class="avatar">₹</div><div class="botbody"><div class="bubble"><span class="typing" aria-label="PolicyPaisa is typing"><i></i><i></i><i></i></span></div></div></div>`); scroll(); }

function resultCard(t) {
  const r = t.result; if (!r) return "";
  if (Array.isArray(r.items)) {
    const tot = r.totals;
    const f = r.facts || {};
    let h = `<div class="lbl">Combined reimbursement breakdown</div>`;
    if (tot) {
      const pct = Math.min(100, (tot.eligible / Math.max(tot.claimed, 1)) * 100);
      h += `<div class="big">${inr(tot.eligible)}<small>eligible of ${inr(tot.claimed)} claimed</small></div>
        <div class="meter"><i class="ok" style="width:${pct}%"></i><i class="over" style="width:${100 - pct}%"></i></div>
        <div class="legend" style="margin-bottom:10px"><span><i class="sw" style="background:var(--teal)"></i>Eligible <b>${inr(tot.eligible)}</b></span>${tot.excess ? `<span><i class="sw" style="background:var(--danger)"></i>Above limit <b>${inr(tot.excess)}</b></span>` : `<span class="chip teal">All within limits</span>`}</div>`;
    }
    h += r.items.map(it => {
      if (it.limit == null) return `<div style="font-size:13px;padding:4px 0"><b>${esc(it.topic)}</b> (${esc(it.clause)})</div>`;
      const row = it.amount != null ? `${inr(it.eligible)} / ${inr(it.amount)} <span class="muted">(limit ${inr(it.limit)})</span>` : `${inr(it.limit)} ${esc(it.per)}`;
      return `<div class="row" style="justify-content:space-between;font-size:13px;padding:4px 0;border-top:1px dashed var(--line)"><span><b>${esc(it.topic)}</b> <span class="chip">${esc(it.clause)}</span></span><span>${row}</span></div>`;
    }).join("");
    const chips = [f.grade && `Grade ${f.grade}`, f.city_type, `Policy ${r.version}`, ...(r.clauses || [])].filter(Boolean).map(c => `<span class="chip">${esc(c)}</span>`).join("");
    return `<div class="result">${h}<div class="facts">${chips}</div></div>`;
  }
  const label = { meals: "Daily meal limit", cab: "Cab limit", hotel: "Hotel limit", mobile: "Mobile & internet limit" }[r.topic];
  let h = "";
  if (r.limit != null) {
    h = `<div class="lbl">${label || "Limit"}</div><div class="big">${inr(r.limit)}<small>${esc(r.per)}</small></div>`;
    if (r.amount != null) {
      const pct = Math.min(100, (r.eligible / Math.max(r.amount, 1)) * 100);
      h += `<div class="meter" role="img" aria-label="${inr(r.eligible)} eligible of ${inr(r.amount)} claimed"><i class="ok" style="width:${pct}%"></i><i class="over" style="width:${100 - pct}%"></i></div>
        <div class="legend"><span><i class="sw" style="background:var(--teal)"></i>Eligible <b>${inr(r.eligible)}</b></span>${r.excess ? `<span><i class="sw" style="background:var(--danger)"></i>Above limit <b>${inr(r.excess)}</b></span>` : `<span class="chip teal">Within the limit</span>`}<span class="muted">of ${inr(r.amount)} claimed</span></div>`;
    }
  } else if (r.topic === "air") h = `<div class="lbl">Flights</div><div class="big" style="font-size:22px">Book ${r.advance_days}+ days ahead</div><div class="muted">Class: ${esc(r.class)}</div>`;
  else if (r.topic === "deadline") h = `<div class="lbl">Claim deadline</div><div class="big">${r.days}<small>days from the expense date</small></div>`;
  else if (r.topic === "payout") h = `<div class="lbl">Payout</div><div class="big">${r.working_days}<small>working days after approval</small></div>`;
  else if (r.topic === "receipt") h = `<div class="lbl">Receipt needed above</div><div class="big">${inr(r.receipt_above)}<small>cab claims always</small></div>`;
  else if (r.topic === "approval") h = `<div class="lbl">Department head approval above</div><div class="big">${inr(r.dept_head_above)}</div>`;
  else if (r.topic === "not_reimbursable") h = `<div class="lbl">Not reimbursable</div><div class="muted" style="font-size:14px;color:var(--ink)">${esc(r.items)}</div>`;
  else return "";
  const f = r.facts || {};
  const chips = [f.grade && `Grade ${f.grade}`, f.city_type, `Policy ${r.version}`, r.clause].filter(Boolean).map(c => `<span class="chip">${esc(c)}</span>`).join("");
  return `<div class="result">${h}<div class="facts">${chips}</div></div>`;
}
function sourcesHtml(t, idx) {
  if (!t.sources.length) return "";
  return `<div class="sources" aria-label="Sources">${t.sources.slice(0, 3).map(s => `<div class="src" data-turn="${idx}" data-id="${s.id}">
    <button type="button" aria-expanded="false"><span class="id">${s.id}</span><span>${esc(s.title)}</span>${s.cited ? '<span class="tag">✓ used for the answer</span>' : '<span class="tag muted" style="color:var(--muted)">retrieved</span>'}</button>
    <div class="body">${esc(s.text)}</div></div>`).join("")}</div>`;
}
function metaHtml(t) {
  const saved = t.baseline.variable > 0 ? Math.round(100 * (1 - t.cost.variable / t.baseline.variable)) : 0;
  const c = [];
  if (t.cache_hit) c.push(`<span class="chip teal" title="Served from the guarded cache: no model call">⚡ cache hit</span>`);
  else if (t.llm_calls === 0) c.push(`<span class="chip teal" title="Answered by rules: no model call">⚡ no model call</span>`);
  else if (t.tier) c.push(`<span class="chip ${t.tier === "small" ? "amber" : ""}" title="Model tier chosen by the router">${t.tier} model</span>`);
  if (t.verification_fallback) c.push(`<span class="chip red" title="The model's wording contained a number that rules could not confirm, so a verified sentence was used">verified rewrite</span>`);
  c.push(`<span class="chip" title="Variable cost of this answer">${usd(t.cost.variable)}</span>`);
  if (saved > 0) c.push(`<span class="chip teal" title="Estimated saving against the basic RAG stack on the same conversation">−${saved}% vs baseline</span>`);
  c.push(`<span class="chip">${t.latency_ms} ms</span>`);
  return c.join("");
}
function addBot(t) {
  const needsHR = t.warning || /contact HR/i.test(t.text);
  const html = `<div class="msg bot" data-turn="${t.turn}"><div class="avatar" aria-hidden="true">₹</div><div class="botbody">
    <div class="bubble">${linkClauses(t.text)}</div>
    ${t.warning ? `<div class="warnbox"><b>The model could not be reached, so this answer used the policy rules directly.</b>${esc(t.warning.message)}${t.warning.hint ? `<br><span class="muted">${esc(t.warning.hint)}</span>` : ""}</div>` : ""}
    ${resultCard(t)}${sourcesHtml(t, t.turn)}
    <div class="metaline">${metaHtml(t)}<div class="actions">
      <button data-act="inspect" title="Show how this answer was made">Steps</button>
      <button data-act="copy" title="Copy answer" aria-label="Copy answer">Copy</button>
      <button data-act="up" title="Helpful" aria-label="Helpful">👍</button>
      <button data-act="down" class="down" title="Not helpful" aria-label="Not helpful">👎</button></div></div>
    ${needsHR ? `<div class="handoff muted">Need a person? <button class="clause-link" data-act="hr">Ask HR with this chat attached</button></div>` : ""}
    </div></div>`;
  $("#msgs").insertAdjacentHTML("beforeend", html); scroll();
}
$("#msgs").addEventListener("click", e => {
  const cl = e.target.closest(".clause-link[data-clause]");
  if (cl) { const m = cl.closest(".msg"); const src = m && $(`.src[data-id="${cl.dataset.clause}"]`, m); if (src) { src.classList.add("open", "flash"); $("button", src).setAttribute("aria-expanded", "true"); src.scrollIntoView({ block: "nearest", behavior: "smooth" }); setTimeout(() => src.classList.remove("flash"), 1300); } else { tab("policy"); $("#psearch").value = cl.dataset.clause; renderPolicy(); } return; }
  const sb = e.target.closest(".src > button");
  if (sb) { const s = sb.parentElement; const o = s.classList.toggle("open"); sb.setAttribute("aria-expanded", o); return; }
  const b = e.target.closest("[data-act]"); if (!b) return;
  const m = b.closest(".msg"); const idx = m ? +m.dataset.turn : -1; const t = S.turns[idx];
  if (b.dataset.act === "copy" && t) navigator.clipboard?.writeText(t.text).then(() => toast("Copied"), () => toast("Copy not allowed here"));
  if (b.dataset.act === "inspect" && t) { select(idx); $("#side").classList.add("open"); }
  if (b.dataset.act === "hr") openHR();
  if ((b.dataset.act === "up" || b.dataset.act === "down") && t) {
    $$("[data-act=up],[data-act=down]", m).forEach(x => x.classList.remove("on"));
    b.classList.add("on");
    api("feedback", { session: S.sid, turn: idx, rating: b.dataset.act }).then(() => toast(b.dataset.act === "up" ? "Thanks for the feedback" : "Thanks. Noted for review"), () => toast("Could not save feedback"));
    if (b.dataset.act === "down" && !m.querySelector(".handoff")) m.querySelector(".botbody").insertAdjacentHTML("beforeend", `<div class="handoff muted">Sorry about that. <button class="clause-link" data-act="hr">Ask HR with this chat attached</button></div>`);
  }
});

/* ---------------------------------------------------------------- side panel */
function renderState(st) {
  st = st || {};
  const box = (k, v, f) => `<div class="statebox ${v ? "" : "empty"}"><small>${k}</small><b>${v ? esc(f ? f(v) : v) : "not yet"}</b></div>`;
  $("#stategrid").innerHTML = box("Topic", st.topic, v => v.replace("_", " ")) + box("Grade", st.grade) + box("City type", st.city_type) + box("Amount", st.amount, inr);
}
function renderTimeline(t) {
  if (!t) return;
  const free = new Set(["understand", "rules", "route", "finish", "verify"]);
  $("#timeline").innerHTML = t.trace.filter(s => s.step !== "finish").map(s => `<li class="${s.usd === 0 ? "free" : ""}"><div class="nm">${esc(s.step)}<em>${s.ms} ms${s.usd ? " · " + usd(s.usd) : " · free"}</em></div><div class="dt">${esc(s.detail)}</div></li>`).join("")
    + `<li class="free"><div class="nm">done<em>${t.latency_ms} ms total</em></div></li>`;
}
function renderCost(t) {
  if (!t) return;
  const o = t.cost.variable, b = t.baseline.variable, mx = Math.max(o, b, 1e-12);
  const saved = b > 0 ? 100 * (1 - o / b) : 0; const T = t.session_totals;
  const sSave = T.base > 0 ? 100 * (1 - T.opt / T.base) : 0;
  $("#costbox").innerHTML = `<div class="save">${saved > 0 ? "−" + saved.toFixed(0) + "%" : "same"}</div><div class="muted" style="font-size:12.5px;margin-bottom:6px">variable cost vs the basic RAG stack (estimated)</div>
    <div class="bars">
      <div class="bar"><span>Baseline</span><div class="track"><div class="fill" style="width:${100 * b / mx}%;background:var(--muted)"></div></div><span>${usd(b)}</span></div>
      <div class="bar"><span>PolicyPaisa</span><div class="track"><div class="fill" style="width:${100 * o / mx}%;background:var(--teal)"></div></div><span>${usd(o)}</span></div></div>
    <div class="row" style="justify-content:space-between;margin-top:8px"><span class="muted" style="font-size:12.5px">Whole chat</span><b style="font-size:13px">${usd(T.opt)} vs ${usd(T.base)} (${sSave > 0 ? "−" + sSave.toFixed(0) + "%" : "0%"})</b></div>
    <div class="muted" style="font-size:12px;margin-top:6px">At this rate, 10,000 questions cost about <b>${usd(o * 10000)}</b> instead of <b>${usd(b * 10000)}</b> (excluding hosting).</div>
    <div class="muted" style="font-size:11.5px;margin-top:6px">Baseline is an estimate: the basic pipeline is dry-run on the same chat (real prompt sizes, no model call). ${t.mock ? "Mock model: token counts are real, wording is simulated." : ""}</div>`;
}
function renderSideCharts(t) {
  const box = $("#sidecharts");
  if (!box) return;
  if (!t) { box.innerHTML = ""; return; }
  const cats = Object.entries((t.cost && t.cost.by_category) || {}).filter(([, v]) => v > 0);
  const palette = ["#0f8a7a", "#f2a33a", "#3b82f6", "#8b5cf6", "#ec4899", "#14b8a6", "#f59e0b", "#64748b", "#94a3b8"];
  const slices = cats.map(([k, v], i) => ({ label: k.replace(/_/g, " "), value: v, fmt: inrCost(v), color: palette[i % palette.length] }));
  let html = "";
  if (slices.length) {
    html += `<div class="panel" style="padding:12px;margin-bottom:8px"><h3 style="margin-top:0">This answer breakdown</h3>${donutChart(slices, inrCost(t.cost.total), "total")}</div>`;
  }
  if (S.turns.length >= 2) {
    const labels = S.turns.map((_, i) => `T${i + 1}`);
    const series = [
      { name: "Baseline", color: "#93a1af", vals: S.turns.map(x => x.baseline.variable) },
      { name: "PolicyPaisa", color: "var(--teal)", vals: S.turns.map(x => x.cost.variable) },
    ];
    html += `<div class="panel" style="padding:12px"><h3 style="margin-top:0">Session cost trend (₹)</h3>${lineGraph(series, labels, inrCost, 130)}</div>`;
  }
  box.innerHTML = html;
  wireCharts(box);
}
function select(i) { S.sel = i; const t = S.turns[i]; renderState(t && t.state); renderTimeline(t); renderCost(t); renderSideCharts(t); }
const TOG = [["state", "Conversation memory", "Rules track topic, grade and city; short context"], ["trim", "Smart retrieval", "Hybrid search, top 3 clauses instead of 10"],
  ["cache", "Guarded cache", "Reuse answers only when facts match"], ["routing", "Model routing", "Small model for simple questions"], ["rules", "Rule engine + verifier", "Numbers computed, then checked"]];
function renderToggles() {
  $("#toggles").innerHTML = TOG.map(([k, n, d]) => `<label class="toggle"><span class="tx"><b>${n}</b><small>${d}</small></span><span class="switch"><input type="checkbox" data-flag="${k}" ${S.flags[k] ? "checked" : ""}><i></i></span></label>`).join("");
  $$("[data-flag]").forEach(i => i.onchange = () => { S.flags[i.dataset.flag] = i.checked; toast(Object.values(S.flags).every(v => !v) ? "All off: this is the basic RAG baseline" : "Updated. Applies to your next message"); });
}

/* ---------------------------------------------------------------- sending (instant client understand preview) */
const _TOPICS_JS = [
  ["not_reimbursable", /\b(alcohol|liquor|beer|wine|fine|penalt|entertainment|family|spouse|movie)/i],
  ["deadline", /\b(deadline|how long|how many days|within how|last date|submit(?:ting)? (?:a )?claim|time limit|window)/i],
  ["payout", /\b(when will i (?:get|receive)|payout|payment time|credited|how soon|when (?:do|will) (?:i|you|finance) (?:get|pay)|reimbursed? (?:to me )?(?:within|take))/i],
  ["approval", /\b(approv|who signs|department head|dept head|sanction)/i],
  ["receipt", /\b(receipt|invoice|proof|bill needed|need a bill)/i],
  ["air", /\b(flight|air ?ticket|airfare|business class|economy|airline|fly)/i],
  ["hotel", /\b(hotel|stay|lodging|accommodation|room)/i],
  ["cab", /\b(cab|taxi|uber|ola|auto ?rickshaw|airport (?:transfer|drop|pickup)|ride)/i],
  ["mobile", /\b(mobile|phone|internet|broadband|wi-?fi|data plan|recharge)/i],
  ["meals", /\b(meal|food|lunch|dinner|breakfast|eat|snack)/i],
];
function previewUnderstand(text, prev) {
  const st = { ...(prev || {}) };
  const hits = _TOPICS_JS.filter(([, re]) => re.test(text)).map(([k]) => k);
  if (hits.length > 1) st.topic = "multi";
  else if (hits.length === 1) { if (hits[0] !== st.topic) st.amount = null; st.topic = hits[0]; }
  const gm = text.match(/\bgrade\s*[-:]?\s*([abc])\b/i) || text.match(/\b(?:i am|i'm|im|my grade is|grade is)\s*(?:in\s*)?(?:a\s+)?([abc])\b/i);
  if (gm) st.grade = gm[1].toUpperCase();
  if (/non[- ]?metro|tier[- ]?[23]|small town|mysuru|mysore|nagpur|jaipur|indore|kochi|coimbatore|lucknow/i.test(text)) st.city_type = "non-metro";
  else if (/\b(?:metro|bengaluru|bangalore|mumbai|delhi|new delhi|chennai|kolkata|hyderabad|pune)\b/i.test(text)) st.city_type = "metro";
  const am = text.match(/(?:₹|rs\.?\s*|inr\s*)\s*([\d][\d,]*)|\b([\d][\d,]*)\s*(?:rupees|rs\b|inr\b|₹)/ig);
  if (am) {
    const nums = am.map(s => parseInt(s.replace(/[^\d]/g, ""), 10)).filter(n => !isNaN(n));
    if (nums.length) st.amount = hits.length > 1 ? nums.reduce((a, b) => a + b, 0) : nums[0];
  }
  return st;
}

async function send(text) {
  text = (text || "").trim(); if (!text || S.busy) return;
  S.busy = true; $("#sendbtn").disabled = true;
  if (!S.turns.length) $("#msgs").innerHTML = "";
  const prev = S.turns.at(-1)?.state;
  const quickSt = previewUnderstand(text, prev);
  renderState(quickSt);
  $("#timeline").innerHTML = `<li class="free"><div class="nm">understand<em>&lt;1 ms · free</em></div><div class="dt">topic=${esc(quickSt.topic || "none")}; grade=${esc(quickSt.grade || "none")}; city=${esc(quickSt.city_type || "none")}</div></li><li><div class="nm">processing…<em>live</em></div><div class="dt">Retrieving policy &amp; generating reply…</div></li>`;
  addUser(text); $("#quick").innerHTML = ""; addTyping();
  try {
    const t = await api("chat", { session: S.sid, message: text, flags: S.flags, version: S.version });
    $("#typing")?.remove(); S.turns.push(t); addBot(t); select(t.turn);
    $("#quick").innerHTML = t.quick.map(q => `<button type="button" data-send="${esc(q.send)}">${esc(q.label)}</button>`).join("");
    refreshStatus().catch(() => {});
  } catch (e) {
    $("#typing")?.remove();
    $("#msgs").insertAdjacentHTML("beforeend", `<div class="msg bot"><div class="avatar">!</div><div class="botbody"><div class="warnbox"><b>Something went wrong</b>${esc(e.message)}<br><button class="btn small" id="retry" style="margin-top:8px">Try again</button></div></div></div>`);
    $("#retry").onclick = () => { $("#retry").closest(".msg").remove(); send(text); };
  } finally { S.busy = false; $("#sendbtn").disabled = false; scroll(); }
}
$("#quick").onclick = e => { const b = e.target.closest("[data-send]"); if (b) send(b.dataset.send); };
$("#form").onsubmit = e => { e.preventDefault(); const v = $("#input").value; $("#input").value = ""; autosize(); send(v); };
const autosize = () => { const i = $("#input"); i.style.height = "auto"; i.style.height = Math.min(i.scrollHeight, 140) + "px"; };
$("#input").addEventListener("input", () => {
  autosize();
  const v = $("#input").value.trim();
  const prev = S.turns.at(-1)?.state;
  renderState(v ? previewUnderstand(v, prev) : prev);
});
$("#input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#form").requestSubmit(); } });
document.addEventListener("keydown", e => {
  if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); tab("chat"); $("#input").focus(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); newChat(); }
  if (e.key === "Escape") { $("#side").classList.remove("open"); $(".modal-bg")?.remove(); }
});
async function newChat() {
  api("reset", { session: S.sid }).catch(() => {}); S.sid = Math.random().toString(36).slice(2) + Date.now().toString(36);
  S.turns = []; S.sel = -1; renderEmpty(); renderState(null);
  $("#timeline").innerHTML = `<li class="free"><div class="dt muted">Ask a question and each step appears here, with its cost and time.</div></li>`;
  $("#costbox").innerHTML = `<div class="muted" style="font-size:13.5px">No answer yet.</div>`;
  if ($("#sidecharts")) $("#sidecharts").innerHTML = "";
  tab("chat");
}
$("#newchat").onclick = newChat;
$("#exportbtn").onclick = () => { if (!S.turns.length) return toast("Nothing to export yet"); location.href = "/api/export?session=" + encodeURIComponent(S.sid); };
async function playDemo() {
  if (S.busy) return; await newChat(); toast("Demo: watch the side panel fill in");
  for (const q of DEMO) { const box = $("#input"); box.value = ""; for (const ch of q) { box.value += ch; await new Promise(r => setTimeout(r, 12)); } box.value = ""; await send(q); await new Promise(r => setTimeout(r, 900)); }
}

/* ---------------------------------------------------------------- HR handoff */
function openHR() {
  const body = S.turns.length ? S.turns.map(t => `Q: ${t.user}\nA: ${t.text}`).join("\n\n") : "";
  const m = document.createElement("div"); m.className = "modal-bg";
  m.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="hrh"><h3 id="hrh">Ask HR</h3>
    <p class="muted" style="margin:0 0 10px">Some questions need a person. This drafts an email with your chat attached. Put your HR team's address in the To field of your mail app.</p>
    <label class="sr" for="hrtext">Message</label><textarea id="hrtext"></textarea>
    <div class="row" style="margin-top:12px;justify-content:flex-end"><button class="btn" id="hrcopy">Copy</button><a class="btn primary" id="hrmail" href="#">Open in email</a><button class="btn" id="hrclose">Close</button></div></div>`;
  document.body.append(m);
  const ta = $("#hrtext", m); ta.value = `Hi HR,\n\nI have a reimbursement question that the assistant could not settle:\n\n[describe your question]\n\n--- Chat with PolicyPaisa (policy ${S.version}) ---\n${body}`;
  const upd = () => $("#hrmail", m).href = "mailto:?subject=" + encodeURIComponent("Reimbursement policy question") + "&body=" + encodeURIComponent(ta.value.slice(0, 1800));
  ta.oninput = upd; upd(); ta.focus();
  $("#hrclose", m).onclick = () => m.remove(); m.onclick = e => { if (e.target === m) m.remove(); };
  $("#hrcopy", m).onclick = () => navigator.clipboard?.writeText(ta.value).then(() => toast("Copied"));
}
$("#hrbtn").onclick = openHR;

/* ---------------------------------------------------------------- Cache Lab */
const PRESETS = [
  ["Different grade", "What is the cab limit for grade B in a metro city?", "What is the cab limit for grade A in a metro city?"],
  ["Different city type", "Hotel limit per night for grade B in a metro?", "Hotel limit per night for grade B in a non-metro city?"],
  ["Different amount", "My cab fare was ₹800, grade B metro. Covered?", "My cab fare was ₹1,500, grade B metro. Covered?"],
  ["Same facts, new wording", "What is the cab limit for grade B in a metro city?", "grade B, metro: how much can I claim for a taxi per trip?"]];
let cacheReady = false;
function fillCacheLab() {
  if (cacheReady || !S.status) return; cacheReady = true;
  $("#presets").innerHTML = PRESETS.map((p, i) => `<button class="btn small" data-p="${i}">${p[0]}</button>`).join("");
  $$("#presets button").forEach(b => b.onclick = () => { const p = PRESETS[b.dataset.p]; $("#ca").value = p[1]; $("#cb").value = p[2]; runCache(); });
  const opts = S.status.versions.map(v => `<option>${v}</option>`).join("");
  $("#cva").innerHTML = opts; $("#cvb").innerHTML = opts; $("#cva").value = $("#cvb").value = S.status.active_version;
  $("#cth").value = S.status.cache_threshold; $("#cthv").textContent = S.status.cache_threshold;
  $("#cth").oninput = () => $("#cthv").textContent = $("#cth").value;
  $("#cgo").onclick = runCache; runCache();
}
async function runCache() {
  try {
    const d = await api("cache-lab", { a: $("#ca").value, b: $("#cb").value, version_a: $("#cva").value, version_b: $("#cvb").value, threshold: +$("#cth").value });
    const keys = ["topic", "grade", "city", "amount", "policy"];
    $("#cout").innerHTML = `<div class="grid g2" style="margin-top:14px">
      <div class="verdict ${d.naive_wrong ? "bad" : "good"}"><h4>Naive cache (similarity only)</h4>${d.naive_reuse ? "Reuses answer A." : "Calls the model."} ${d.naive_wrong ? "<b>Wrong answer for this question.</b>" : d.naive_reuse ? "Safe here." : ""}</div>
      <div class="verdict ${d.guarded_reuse || d.differs.length ? "good" : ""}"><h4>Guarded cache (PolicyPaisa)</h4>${esc(d.verdict)}</div></div>
      <div class="panel" style="margin-top:12px"><h3>Similarity ${d.similarity.toFixed(2)} vs threshold ${d.threshold}</h3>
      <div class="gauge" role="img" aria-label="Similarity ${d.similarity} threshold ${d.threshold}"><div class="fill" style="width:${Math.max(0, d.similarity) * 100}%"></div><div class="th" style="left:${d.threshold * 100}%" data-l="threshold"></div></div>
      <p class="muted" style="margin:6px 0 14px">Wording alone says "${d.similarity >= d.threshold ? "same question" : "different question"}". The facts decide whether the answer is actually reusable.</p>
      <table class="diff"><tr><th>Fact the answer depends on</th><th>A</th><th>B</th></tr>${keys.map(k => `<tr><td>${k}</td><td class="${d.differs.includes(k) ? "d" : ""}">${esc(d.facts_a[k] ?? "–")}</td><td class="${d.differs.includes(k) ? "d" : ""}">${esc(d.facts_b[k] ?? "–")}</td></tr>`).join("")}</table></div>`;
  } catch (e) { $("#cout").innerHTML = `<div class="banner">${esc(e.message)}</div>`; }
}

/* ---------------------------------------------------------------- interactive charts */
function donutChart(slices, centerVal, centerSub) {
  const total = slices.reduce((s, x) => s + Math.max(0, x.value), 0);
  if (total <= 0) return `<p class="muted">No non-zero values to chart yet.</p>`;
  const cx = 85, cy = 85, R = 72, r = 44;
  let ang = -Math.PI / 2;
  const paths = slices.map((sl, idx) => {
    const frac = Math.max(0, sl.value) / total;
    const pct = (frac * 100).toFixed(1);
    const tip = `${esc(sl.label)}: ${esc(sl.fmt)} (${pct}%)`;
    if (frac >= 0.9999) {
      return `<path class="slice" data-slice="${idx}" data-tip="${tip}" fill="${sl.color}" d="M ${cx} ${cy - R} A ${R} ${R} 0 1 1 ${cx - 0.01} ${cy - R} L ${cx - 0.01} ${cy - r} A ${r} ${r} 0 1 0 ${cx} ${cy - r} Z"/>`;
    }
    const a0 = ang, a1 = ang + frac * Math.PI * 2; ang = a1;
    const large = frac > 0.5 ? 1 : 0;
    const x0 = cx + R * Math.cos(a0), y0 = cy + R * Math.sin(a0);
    const x1 = cx + R * Math.cos(a1), y1 = cy + R * Math.sin(a1);
    const ix1 = cx + r * Math.cos(a1), iy1 = cy + r * Math.sin(a1);
    const ix0 = cx + r * Math.cos(a0), iy0 = cy + r * Math.sin(a0);
    return `<path class="slice" data-slice="${idx}" data-tip="${tip}" fill="${sl.color}" d="M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${R} ${R} 0 ${large} 1 ${x1.toFixed(2)} ${y1.toFixed(2)} L ${ix1.toFixed(2)} ${iy1.toFixed(2)} A ${r} ${r} 0 ${large} 0 ${ix0.toFixed(2)} ${iy0.toFixed(2)} Z"/>`;
  }).join("");
  const legend = slices.map((sl, idx) => {
    const pct = (100 * Math.max(0, sl.value) / total).toFixed(1);
    return `<div class="item" data-slice="${idx}" data-tip="${esc(sl.label)}: ${esc(sl.fmt)} (${pct}%)"><i class="sw" style="background:${sl.color}"></i><span>${esc(sl.label)}</span><span>${esc(sl.fmt)}</span></div>`;
  }).join("");
  return `<div class="chart-box"><div class="donut-wrap">
    <svg class="donut-svg" viewBox="0 0 170 170" role="img" aria-label="Pie chart">${paths}
      <text x="${cx}" y="${cy - 2}" text-anchor="middle" style="fill:var(--ink);font-weight:700;font-size:15px">${esc(centerVal)}</text>
      <text x="${cx}" y="${cy + 14}" text-anchor="middle" style="fill:var(--muted);font-size:11px">${esc(centerSub || "")}</text>
    </svg>
    <div class="donut-legend">${legend}</div></div>
    <div class="chart-tip">Hover or click a slice to inspect details.</div></div>`;
}

function lineGraph(series, labels, fmtY, H = 175) {
  const W = 520, padL = 56, padR = 16, padT = 16, padB = 28;
  const allVals = series.flatMap(s => s.vals);
  const mx = Math.max(...allVals, 1e-12), mn = 0;
  const n = Math.max(labels.length, 1);
  const xOf = i => n === 1 ? (padL + (W - padL - padR) / 2) : padL + (i / (n - 1)) * (W - padL - padR);
  const yOf = v => padT + (1 - (v - mn) / (mx - mn)) * (H - padT - padB);
  const grid = [0, 0.5, 1].map(f => {
    const y = yOf(mn + f * (mx - mn));
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--line)" stroke-dasharray="3,3"/><text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end">${esc(fmtY(mn + f * (mx - mn)))}</text>`;
  }).join("");
  const xLbls = labels.map((l, i) => `<text x="${xOf(i).toFixed(1)}" y="${H - 6}" text-anchor="middle">${esc(l)}</text>`).join("");
  const lines = series.map(s => {
    const pts = s.vals.map((v, i) => `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
    const dots = s.vals.map((v, i) => `<circle class="pt" cx="${xOf(i).toFixed(1)}" cy="${yOf(v).toFixed(1)}" r="4" fill="${s.color}" data-tip="${esc(s.name)} (${esc(labels[i])}): ${esc(fmtY(v))}"/>`).join("");
    return `<polyline fill="none" stroke="${s.color}" stroke-width="2.5" stroke-linejoin="round" points="${pts}"/>${dots}`;
  }).join("");
  const leg = series.map(s => `<span style="font-size:12px"><i class="sw" style="background:${s.color}"></i>${esc(s.name)}</span>`).join(" ");
  return `<div class="chart-box"><svg class="line-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Line graph">${grid}${xLbls}${lines}</svg>
    <div class="row" style="justify-content:space-between;margin-top:4px"><div>${leg}</div><div class="chart-tip" style="margin:0">Hover a point for exact value</div></div></div>`;
}

function wireCharts(root = document) {
  $$(".chart-box", root).forEach(box => {
    const tip = $(".chart-tip", box);
    const setActive = (idx, text) => {
      $$("[data-slice]", box).forEach(el => el.classList.toggle("active", el.dataset.slice === idx));
      if (tip && text) tip.textContent = text;
    };
    $$("[data-slice]", box).forEach(el => {
      const fn = () => setActive(el.dataset.slice, el.dataset.tip);
      el.addEventListener("mouseenter", fn);
      el.addEventListener("click", fn);
    });
    $$("[data-tip]:not([data-slice])", box).forEach(el => {
      const fn = () => { if (tip) tip.textContent = el.dataset.tip; };
      el.addEventListener("mouseenter", fn);
      el.addEventListener("click", fn);
    });
  });
}

/* ---------------------------------------------------------------- Claim Calculator */
let calcReady = false;
function fillCalc() {
  if (!S.status) return;
  if (!calcReady) {
    calcReady = true;
    const sel = $("#kc-ver");
    sel.innerHTML = S.status.versions.map(v => `<option value="${v}">Policy ${v}</option>`).join("");
    sel.value = S.version || S.status.active_version;
    ["meals", "cab", "hotel", "mobile"].forEach(k => {
      $("#kc-" + k).addEventListener("input", () => { $("#kc-" + k + "-v").textContent = inr($("#kc-" + k).value); runCalc(); });
    });
    ["grade", "city", "ver"].forEach(k => $("#kc-" + k).addEventListener("change", runCalc));
    $("#kc-reset").onclick = () => {
      $("#kc-meals").value = 800; $("#kc-cab").value = 1100; $("#kc-hotel").value = 4500; $("#kc-mobile").value = 1200;
      ["meals", "cab", "hotel", "mobile"].forEach(k => $("#kc-" + k + "-v").textContent = inr($("#kc-" + k).value));
      runCalc();
    };
    $("#kc-ask").onclick = () => {
      const g = $("#kc-grade").value, c = $("#kc-city").value;
      const q = `I am Grade ${g} in a ${c} city. Check my reimbursement for meals ₹${$("#kc-meals").value}, cab ₹${$("#kc-cab").value}, hotel ₹${$("#kc-hotel").value}, and mobile ₹${$("#kc-mobile").value}.`;
      tab("chat"); send(q);
    };
    $("#kc-submit-hr").onclick = () => {
      const d = S.lastCalc;
      if (!d) return;
      const sum = d.items.filter(x => x.claimed > 0).map(x => `${x.topic} ${inr(x.claimed)}`).join(", ") || "No amounts";
      openClaimModal({
        grade: d.grade, city_type: d.city_type, version: d.version,
        summary: sum, claimed: d.totals.claimed, eligible: d.totals.eligible, excess: d.totals.excess,
        items: d.items, needs_receipt: d.totals.needs_receipt, receipt_above: d.rules?.receipt_above,
      });
    };
  }
  const sel = $("#kc-ver");
  if (sel && S.status) {
    const prev = sel.value || S.version || S.status.active_version;
    sel.innerHTML = S.status.versions.map(v => `<option value="${v}">Policy ${v}</option>`).join("");
    sel.value = S.status.versions.includes(prev) ? prev : S.status.active_version;
  }
  runCalc();
}
async function runCalc() {
  try {
    const d = await api("calculate", {
      grade: $("#kc-grade").value, city_type: $("#kc-city").value, version: $("#kc-ver").value,
      meals: +$("#kc-meals").value, cab: +$("#kc-cab").value, hotel: +$("#kc-hotel").value, mobile: +$("#kc-mobile").value,
    });
    S.lastCalc = d;
    const t = d.totals, r = d.rules;
    const pie = donutChart([
      { label: "Eligible payout", value: t.eligible, fmt: inr(t.eligible), color: "#0f8a7a" },
      { label: "Out-of-pocket excess", value: t.excess, fmt: inr(t.excess), color: "#b42318" },
    ], inr(t.eligible), "eligible");
    const rows = d.items.map(it => {
      const pct = it.claimed > 0 ? Math.min(100, (it.eligible / it.claimed) * 100) : 100;
      return `<div style="margin-bottom:10px">
        <div class="row" style="justify-content:space-between;font-size:13.5px"><b>${esc(it.label)} <span class="chip">${it.clause}</span></b><span>${inr(it.eligible)} / ${inr(it.claimed)} <span class="muted">(limit ${inr(it.limit)})</span></span></div>
        <div class="meter" style="margin:4px 0 2px"><i class="ok" style="width:${pct}%"></i><i class="over" style="width:${100 - pct}%"></i></div>
      </div>`;
    }).join("");
    $("#kc-out").innerHTML = `<div class="grid g2" style="grid-template-columns:repeat(3,1fr);margin-bottom:12px">
        <div class="panel stat"><small>Claimed</small><b>${inr(t.claimed)}</b></div>
        <div class="panel stat"><small>Eligible</small><b style="color:var(--teal)">${inr(t.eligible)}</b></div>
        <div class="panel stat"><small>Out of pocket</small><b style="color:${t.excess ? "var(--danger)" : "var(--ink)"}">${inr(t.excess)}</b></div>
      </div>
      <div class="panel" style="margin-bottom:12px"><h3>Payout vs Excess (₹)</h3>${pie}
        <div class="facts" style="margin-top:12px">
          <span class="chip ${t.needs_receipt ? "amber" : "teal"}">${t.needs_receipt ? "Receipt required" : "No receipt needed"}</span>
          <span class="chip ${t.needs_dept_head ? "amber" : "teal"}">${t.needs_dept_head ? `Dept head approval (> ${inr(r.dept_head_above)})` : "Manager approval only"}</span>
          <span class="chip">Submit within ${r.submit_within_days} days</span>
          <span class="chip">Payout in ${r.payout_working_days} working days</span>
        </div>
      </div>
      <div class="panel"><h3>Category limits (Grade ${esc(d.grade)} · ${esc(d.city_type)})</h3>${rows}</div>`;
    wireCharts($("#kc-out"));
  } catch (e) { $("#kc-out").innerHTML = `<div class="banner">${esc(e.message)}</div>`; }
}

/* ---------------------------------------------------------------- HR Portal */
function fmtBytes(n) {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  return `${(v / (1024 * 1024)).toFixed(1)} MB`;
}

function guessReceiptCategory(filename) {
  const s = String(filename || "").toLowerCase();
  if (/(cab|taxi|uber|ola|auto|ride)/.test(s)) return "cab";
  if (/(hotel|stay|room|inn|lodge)/.test(s)) return "hotel";
  if (/(meal|food|lunch|dinner|breakfast|cafe)/.test(s)) return "meals";
  if (/(mobile|phone|internet|wifi|broadband|bill)/.test(s)) return "mobile";
  return "general";
}

function openClaimModal(def = {}) {
  const receiptAbove = Number(def.receipt_above ?? 200);
  const reqChips = [];
  if (Array.isArray(def.items)) {
    for (const it of def.items) {
      if (it.claimed <= 0) continue;
      if (it.topic === "cab") reqChips.push("Cab receipt (§3.1/§3.2)");
      else if (it.topic === "hotel") reqChips.push("Hotel invoice (§4.1/§4.2)");
      else if (it.topic === "mobile") reqChips.push("Mobile bill (§5.1)");
      else if (it.topic === "meals" && it.claimed > receiptAbove) reqChips.push(`Meals receipt (> ${inr(receiptAbove)}, §7.2)`);
    }
  }
  const receiptsRequired = Boolean(def.needs_receipt || reqChips.length);
  const staged = [];

  const m = document.createElement("div"); m.className = "modal-bg";
  m.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="cmh"><h3 id="cmh">Submit Claim for HR Approval</h3>
    <p class="muted" style="margin:0 0 12px">Claims above ₹10,000 (§7.3) or late exceptions (§7.1) are routed to HR / Department Head.</p>
    <div class="row2">
      <div class="field"><label for="cm-emp">Employee name</label><input id="cm-emp" value="${esc(def.employee || (S.empUser && S.empUser.name) || "Employee")}"></div>
      <div class="field"><label for="cm-email">Employee email (for status alerts)</label><input id="cm-email" type="email" value="${esc(def.employee_email || (S.empUser && S.empUser.email) || "")}" placeholder="name@company.com"></div>
    </div>
    <div class="row2">
      <div class="field"><label for="cm-grade">Grade</label><select id="cm-grade"><option value="A">A</option><option value="B">B</option><option value="C">C</option></select></div>
      <div class="field"><label for="cm-city">City type</label><select id="cm-city"><option value="metro">Metro</option><option value="non-metro">Non-metro</option></select></div>
    </div>
    <div class="row2">
      <div class="field"><label for="cm-claimed">Claimed (₹)</label><input id="cm-claimed" type="number" min="0" value="${Number(def.claimed || 0)}"></div>
      <div class="field"><label for="cm-sum">Expense summary</label><input id="cm-sum" value="${esc(def.summary || "")}" placeholder="e.g. Hotel ₹6,500 + Cab ₹1,100"></div>
    </div>
    <div class="receipt-box" id="cm-rec-box">
      <div class="row" style="justify-content:space-between;margin-bottom:6px">
        <label for="cm-receipts" style="font-size:12.5px;font-weight:700;color:var(--muted)">Required receipts (optional)</label>
        <span id="cm-rec-status" class="chip ${receiptsRequired ? "amber" : ""}">${receiptsRequired ? "Receipt required by policy" : "Optional"}</span>
      </div>
      ${reqChips.length ? `<div class="facts" style="margin:0 0 8px">${reqChips.map(c => `<span class="chip">${esc(c)}</span>`).join("")}</div>` : `<div class="muted" style="font-size:12px;margin-bottom:8px">Cab claims, hotel/mobile invoices, and expenses above ${inr(receiptAbove)} require receipts (§7.2).</div>`}
      <input id="cm-receipts" type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.webp" style="width:100%;font-size:13px">
      <div class="muted" style="font-size:11.5px;margin-top:4px">Accepted: PDF, PNG, JPG, WEBP (max 10 MB each, up to 10 files).</div>
      <div class="receipt-list" id="cm-rec-list"></div>
    </div>
    <div class="field"><label for="cm-note">Note / exception reason</label><textarea id="cm-note" style="min-height:70px" placeholder="Optional reason or invoice reference…">${esc(def.note || "")}</textarea></div>
    <div class="row" style="justify-content:flex-end;margin-top:8px"><button class="btn" id="cm-cancel">Cancel</button><button class="btn primary" id="cm-send">Submit to HR</button></div></div>`;
  document.body.append(m);
  $("#cm-grade", m).value = def.grade || "B";
  $("#cm-city", m).value = def.city_type || "metro";
  $("#cm-cancel", m).onclick = () => m.remove();
  m.onclick = e => { if (e.target === m) m.remove(); };

  const renderStagedReceipts = () => {
    const box = $("#cm-rec-box", m);
    const list = $("#cm-rec-list", m);
    const badgeEl = $("#cm-rec-status", m);
    box.classList.toggle("has-files", staged.length > 0);
    if (staged.length) {
      badgeEl.className = "chip teal";
      badgeEl.textContent = `${staged.length} receipt${staged.length > 1 ? "s" : ""} attached`;
    } else {
      badgeEl.className = `chip ${receiptsRequired ? "amber" : ""}`;
      badgeEl.textContent = receiptsRequired ? "Receipt required by policy" : "Optional";
    }
    list.innerHTML = staged.map((item, idx) => `<div class="receipt-item">
      <span class="rname" title="${esc(item.file.name)}">${esc(item.file.name)}</span>
      <span class="muted">${fmtBytes(item.file.size)}</span>
      <select data-rcat="${idx}" aria-label="Receipt category">
        ${[["general", "General"], ["cab", "Cab"], ["hotel", "Hotel"], ["meals", "Meals"], ["mobile", "Mobile"]].map(([k, l]) => `<option value="${k}"${item.category === k ? " selected" : ""}>${l}</option>`).join("")}
      </select>
      <button type="button" class="btn small" data-rdel="${idx}" aria-label="Remove receipt">×</button>
    </div>`).join("");
    $$("[data-rcat]", list).forEach(sel => sel.onchange = () => { staged[+sel.dataset.rcat].category = sel.value; });
    $$("[data-rdel]", list).forEach(btn => btn.onclick = () => { staged.splice(+btn.dataset.rdel, 1); renderStagedReceipts(); });
  };

  $("#cm-receipts", m).onchange = e => {
    const files = [...(e.target.files || [])];
    for (const f of files) {
      if (staged.length >= 10) { toast("Maximum 10 receipts per claim", 3500); break; }
      if (f.size > 10 * 1024 * 1024) { toast(`${f.name} exceeds 10 MB limit`, 3500); continue; }
      const dup = staged.some(x => x.file.name === f.name && x.file.size === f.size);
      if (!dup) staged.push({ file: f, category: guessReceiptCategory(f.name) });
    }
    e.target.value = "";
    renderStagedReceipts();
  };

  $("#cm-send", m).onclick = async () => {
    const claimed = +$("#cm-claimed", m).value || 0;
    const eligible = def.eligible != null && claimed === Number(def.claimed) ? def.eligible : claimed;
    const excess = Math.max(0, claimed - eligible);
    const sendBtn = $("#cm-send", m);
    sendBtn.disabled = true;
    sendBtn.textContent = "Submitting…";
    try {
      let res;
      if (staged.length) {
        const fd = new FormData();
        fd.append("employee", $("#cm-emp", m).value || "Employee");
        fd.append("employee_email", $("#cm-email", m).value || "");
        fd.append("grade", $("#cm-grade", m).value);
        fd.append("city_type", $("#cm-city", m).value);
        fd.append("version", def.version || S.version || "");
        fd.append("summary", $("#cm-sum", m).value || "Reimbursement request");
        fd.append("claimed", String(claimed));
        fd.append("eligible", String(eligible));
        fd.append("excess", String(excess));
        fd.append("note", $("#cm-note", m).value || "");
        fd.append("receipt_categories", JSON.stringify(staged.map(x => x.category)));
        staged.forEach(x => fd.append("receipts", x.file));
        const headers = S.hrToken ? { "X-HR-Token": S.hrToken } : {};
        const r = await fetch("/api/hr/claims", { method: "POST", headers, body: fd });
        let d = null; try { d = await r.json(); } catch {}
        if (!r.ok) throw new Error((d && (d.detail || d.message)) || `Request failed (${r.status})`);
        res = d;
      } else {
        res = await api("hr/claims", {
          employee: $("#cm-emp", m).value || "Employee",
          employee_email: $("#cm-email", m).value || "",
          grade: $("#cm-grade", m).value,
          city_type: $("#cm-city", m).value,
          version: def.version || S.version,
          summary: $("#cm-sum", m).value || "Reimbursement request",
          claimed, eligible, excess,
          note: $("#cm-note", m).value || "",
        });
      }
      m.remove();
      const baseMsg = `Submitted ${res.claim.id} to HR${staged.length ? ` (${staged.length} receipt${staged.length > 1 ? "s" : ""} attached)` : ""}`;
      const mails = [res.mail, res.employee_mail].filter(Boolean);
      const sentTo = mails.filter(x => x.status === "sent").flatMap(x => x.to || []);
      const failed = mails.find(x => x.status === "failed");
      const notSent = mails.find(x => x.status === "not_sent");
      if (failed && sentTo.length) toast(`${baseMsg} · Sent to ${sentTo.join(", ")}, failed for ${(failed.to || []).join(", ")}: ${failed.reason}`, 5500);
      else if (failed) toast(`${baseMsg} · Email failed: ${failed.reason}`, 5500);
      else if (sentTo.length) toast(`${baseMsg} · Email sent to ${sentTo.join(", ")}`, 4000);
      else if (notSent) toast(`${baseMsg} · Saved to Outbox (email not configured)`, 4500);
      else toast(baseMsg);
      if (S.hrToken) { loadHR(); tab("hr"); }
    } catch (e) {
      toast(e.message, 4000);
      if (sendBtn.isConnected) { sendBtn.disabled = false; sendBtn.textContent = "Submit to HR"; }
    }
  };
}

function mailToast(mail, baseMsg) {
  if (!mail) return toast(baseMsg);
  if (mail.status === "sent") return toast(`${baseMsg} · Email sent to ${mail.to.join(", ")}`, 3500);
  if (mail.status === "not_sent") return toast(`${baseMsg} · Saved to Outbox (SMTP not configured)`, 3500);
  if (mail.status === "failed") return toast(`${baseMsg} · Email failed: ${mail.reason}`, 4500);
  return toast(baseMsg);
}

function renderHRLogin(hintUser = "hr", errMsg = "") {
  if ($("#hr-authbar")) $("#hr-authbar").style.display = "none";
  $("#hr-summary").innerHTML = "";
  $("#hr-body").innerHTML = `<div class="row2">
    <div class="panel">
      <h3>HR Portal Sign In</h3>
      <p class="muted" style="font-size:13px;margin:0 0 12px">Configured via <code>HR_USER</code> and <code>HR_PASSWORD</code> in <code>.env</code>.</p>
      ${errMsg ? `<div class="banner">${esc(errMsg)}</div>` : ""}
      <form id="hr-login-form">
        <div class="field"><label for="hr-lu">HR Username</label><input id="hr-lu" value="${esc(hintUser || "hr")}" autocomplete="username"></div>
        <div class="field"><label for="hr-lp">HR Password</label><input id="hr-lp" type="password" autocomplete="current-password" placeholder="Default: policypaisa-hr"></div>
        <button class="btn primary" type="submit">Unlock HR Portal</button>
      </form>
    </div>
    <div class="panel">
      <h3>Mistaken Approval or Rejection?</h3>
      <p class="muted" style="font-size:13px;margin:0 0 12px">Employees can open a reversal Pull Request for HR review without needing HR login.</p>
      <div class="field"><label for="ap-cid">Claim ID</label><input id="ap-cid" placeholder="e.g. CLM-1003"></div>
      <div class="field"><label for="ap-to">Requested status</label><select id="ap-to"><option value="pending">Re-open (Pending)</option><option value="approved">Approve</option><option value="needs_receipt">Needs receipt</option></select></div>
      <div class="field"><label for="ap-by">Your name / email</label><input id="ap-by" placeholder="Rohan Kapoor"></div>
      <div class="field"><label for="ap-why">Reason</label><input id="ap-why" placeholder="Rejected by mistake; receipt attached"></div>
      <button class="btn" id="ap-send">Open Mistake Reversal PR</button>
    </div>
  </div>`;
  $("#hr-login-form").onsubmit = async e => {
    e.preventDefault();
    try {
      const res = await api("hr/login", { username: $("#hr-lu").value, password: $("#hr-lp").value });
      S.hrToken = res.token;
      try { sessionStorage.setItem("pp-hr-tok", res.token); } catch {}
      S.hrData = res.hr;
      toast("HR Portal unlocked");
      renderHR();
    } catch (err) {
      renderHRLogin($("#hr-lu").value, err.message);
    }
  };
  $("#ap-send").onclick = async () => {
    const cid = $("#ap-cid").value.trim().toUpperCase();
    if (!cid) return toast("Enter a Claim ID (e.g. CLM-1003)");
    try {
      const res = await api(`hr/claims/${encodeURIComponent(cid)}/appeal`, {
        claim_id: cid, to_status: $("#ap-to").value, reason: $("#ap-why").value, requested_by: $("#ap-by").value || "Employee",
      });
      toast(`Opened ${res.pr.id} for HR review`);
      $("#ap-why").value = "";
    } catch (err) { toast(err.message, 4000); }
  };
}

async function loadHR() {
  if (!S.hrToken) {
    try {
      const a = await api("hr/auth");
      renderHRLogin(a.hint_user || "hr");
    } catch { renderHRLogin("hr"); }
    return;
  }
  try { S.hrData = await api("hr"); renderHR(); }
  catch (e) {
    if (!S.hrToken) renderHRLogin("hr", e.message);
    else $("#hr-body").innerHTML = `<div class="banner">${esc(e.message)}</div>`;
  }
}

if ($("#hr-logout")) $("#hr-logout").onclick = async () => {
  await api("hr/logout", {}).catch(() => {});
  S.hrToken = ""; S.hrData = null;
  try { sessionStorage.removeItem("pp-hr-tok"); } catch {}
  toast("HR Portal locked");
  loadHR();
};

function parseClaimBreakdown(c) {
  const out = [];
  const re = /([A-Za-z][A-Za-z &/()-]{1,28}?)\s*(?:₹|rs\.?\s*|inr\s*)([\d,]+)/gi;
  let m;
  while ((m = re.exec(c.summary || "")) !== null) {
    const label = m[1].replace(/^(?:and|for|on|\+|,)\s+/i, "").trim();
    const val = Number(m[2].replace(/,/g, ""));
    if (label && val > 0) out.push({ label, value: val });
  }
  return out;
}

function renderHR() {
  const d = S.hrData; if (!d) return;
  if ($("#hr-authbar")) $("#hr-authbar").style.display = "flex";
  const sm = d.summary;
  if ($("#hr-pr-cnt")) $("#hr-pr-cnt").textContent = sm.open_prs ? `(${sm.open_prs})` : "";
  const badge = st => ({
    pending: `<span class="chip amber">Pending</span>`,
    approved: `<span class="chip teal">Approved</span>`,
    needs_receipt: `<span class="chip amber">Needs receipt</span>`,
    rejected: `<span class="chip red">Rejected</span>`,
    open: `<span class="chip amber">Open PR</span>`,
    merged: `<span class="chip teal">Merged</span>`,
    closed: `<span class="chip">Closed</span>`,
  }[st] || `<span class="chip">${esc(st)}</span>`);

  const pie = donutChart([
    { label: "Pending", value: sm.pending_inr, fmt: inr(sm.pending_inr), color: "#f2a33a" },
    { label: "Approved", value: sm.approved_inr, fmt: inr(sm.approved_inr), color: "#0f8a7a" },
    { label: "Needs receipt", value: sm.needs_receipt_inr, fmt: inr(sm.needs_receipt_inr), color: "#3b82f6" },
    { label: "Rejected", value: sm.rejected_inr, fmt: inr(sm.rejected_inr), color: "#b42318" },
  ].filter(x => x.value > 0), inr(sm.pending_inr + sm.approved_inr + sm.needs_receipt_inr + sm.rejected_inr), "total queue");

  $("#hr-summary").innerHTML = `<div class="grid g2" style="margin-bottom:14px">
    <div class="grid g2" style="grid-template-columns:repeat(2,1fr)">
      <div class="panel stat"><small>Pending review</small><b style="color:var(--accent-ink)">${sm.pending}</b><span>${inr(sm.pending_inr)} awaiting action</span></div>
      <div class="panel stat"><small>Approved</small><b style="color:var(--teal)">${sm.approved}</b><span>${inr(sm.approved_inr)} cleared for payout</span></div>
      <div class="panel stat"><small>Open Pull Requests</small><b>${sm.open_prs || 0}</b><span>Reversals &amp; policy drafts</span></div>
      <div class="panel stat"><small>Active policy</small><b>${esc(d.active_version.toUpperCase())}</b><span>${d.v3_active ? "Custom HR v3 live" : "Standard v2 active"}</span></div>
    </div>
    <div class="panel"><h3 style="margin-top:0">Queue value by status (₹)</h3>${pie}</div>
  </div>`;
  wireCharts($("#hr-summary"));

  if (S.hrTab === "approvals") {
    const q = S.hrQuery.trim().toLowerCase();
    const list = d.claims.filter(c => (S.hrFilter === "all" || c.status === S.hrFilter) &&
      (!q || (c.id + " " + c.employee + " " + c.summary + " " + c.note).toLowerCase().includes(q)));
    if (!list.some(c => c.id === S.hrSelectedId)) S.hrSelectedId = list[0]?.id || null;
    const sel = list.find(c => c.id === S.hrSelectedId) || d.claims[0] || null;

    let selHtml = "";
    if (sel) {
      const palette = ["#0f8a7a", "#f2a33a", "#3b82f6", "#8b5cf6", "#ec4899"];
      const parsed = parseClaimBreakdown(sel);
      const itemPie = parsed.length
        ? donutChart(parsed.map((x, i) => ({ label: x.label, value: x.value, fmt: inr(x.value), color: palette[i % palette.length] })), inr(sel.claimed), "claimed")
        : donutChart([
            { label: "Eligible payout", value: sel.eligible, fmt: inr(sel.eligible), color: "#0f8a7a" },
            { label: "Above limit", value: sel.excess, fmt: inr(sel.excess), color: "#b42318" },
          ].filter(x => x.value > 0), inr(sel.eligible), "eligible");
      const eligPie = donutChart([
        { label: "Eligible payout", value: sel.eligible, fmt: inr(sel.eligible), color: "#0f8a7a" },
        { label: "Out-of-pocket excess", value: sel.excess, fmt: inr(sel.excess), color: "#b42318" },
      ].filter(x => x.value > 0), inr(sel.eligible), "eligible");
      const deptTh = (d.base_v2 && d.base_v2.dept_head_above) || 10000;
      const cmpBars = [
        { label: "Claimed", val: sel.claimed, color: "var(--accent)" },
        { label: "Eligible", val: sel.eligible, color: "var(--teal)" },
        { label: "Excess", val: sel.excess, color: "var(--danger)" },
        { label: "Dept head (§7.3)", val: deptTh, color: "var(--muted)" },
      ];
      const mxCmp = Math.max(...cmpBars.map(x => x.val), 1);
      const barsHtml = cmpBars.map(b => `<div class="bar" style="grid-template-columns:115px 1fr 82px"><span>${esc(b.label)}</span><div class="track"><div class="fill" style="width:${100 * b.val / mxCmp}%;background:${b.color}"></div></div><span><b>${inr(b.val)}</b></span></div>`).join("");
      const histHtml = (sel.history || []).slice().reverse().map(h => `<div style="font-size:12.5px;padding:3px 0;border-top:1px dashed var(--line)"><b>${esc(h.action)}</b> (${esc(h.actor)}) ${h.from ? `${esc(h.from)} → ` : ""}${esc(h.to)}${h.note ? ` · <span class="muted">${esc(h.note)}</span>` : ""} <span class="muted" style="float:right">${esc(h.ts)}</span></div>`).join("");

      selHtml = `<div class="panel" style="margin-bottom:12px;border-color:var(--accent)">
        <div class="row" style="justify-content:space-between;margin-bottom:10px">
          <div><h3 style="margin:0">${esc(sel.employee)} · ${esc(sel.id)} visual breakdown</h3><span class="muted" style="font-size:13px">${esc(sel.summary)} · Grade ${esc(sel.grade)} (${esc(sel.city_type)})${sel.employee_email ? ` · ${esc(sel.employee_email)}` : ""}</span></div>
          ${badge(sel.status)}
        </div>
        <div class="grid g2">
          <div><h4 style="margin:0 0 6px;font-size:13.5px">${parsed.length ? "Expense mix pie chart (₹)" : "Eligible vs excess pie chart (₹)"}</h4>${itemPie}</div>
          <div>
            <h4 style="margin:0 0 6px;font-size:13.5px">Claim vs policy thresholds (₹)</h4>
            ${barsHtml}
            <div style="margin-top:12px"><h4 style="margin:0 0 6px;font-size:13.5px">Eligible vs excess share</h4>${eligPie}</div>
          </div>
        </div>
        ${histHtml ? `<div style="margin-top:10px"><h4 style="margin:0 0 4px;font-size:12.5px;text-transform:uppercase;color:var(--muted)">Decision &amp; PR audit trail</h4>${histHtml}</div>` : ""}
        ${(sel.receipts && sel.receipts.length) ? `<div style="margin-top:10px"><h4 style="margin:0 0 6px;font-size:12.5px;text-transform:uppercase;color:var(--muted)">Attached receipts (${sel.receipts.length})</h4><div class="row">${sel.receipts.map(r => `<button type="button" class="receipt-chip" data-view-rec="${esc(r.id)}" data-cid="${esc(sel.id)}" data-fname="${esc(r.filename)}">📄 ${esc(r.filename)} <span class="muted">(${esc(r.category || "general")} · ${fmtBytes(r.size)})</span></button>`).join("")}</div></div>` : ""}
      </div>`;
    }

    const statuses = [["all", "All"], ["pending", "Pending"], ["needs_receipt", "Needs receipt"], ["approved", "Approved"], ["rejected", "Rejected"]];
    $("#hr-body").innerHTML = `${selHtml}<div class="panel" style="margin-bottom:12px">
      <div class="row" style="justify-content:space-between;gap:10px">
        <div class="seg">${statuses.map(([k, l]) => `<button data-hrf="${k}" aria-pressed="${S.hrFilter === k}">${l}</button>`).join("")}</div>
        <div class="row" style="flex:1;justify-content:flex-end">
          <input id="hr-search" class="sel" style="min-width:190px;padding:7px 11px" value="${esc(S.hrQuery)}" placeholder="Search employee, ID, expense…">
          <button class="btn primary small" id="hr-new">+ New Claim</button>
        </div>
      </div></div>
      ${list.length ? list.map(c => `<div class="panel hr-card" style="margin-bottom:10px;cursor:pointer;${c.id === S.hrSelectedId ? "border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-soft)" : ""}" data-cid="${esc(c.id)}">
        <div class="row" style="justify-content:space-between;align-items:flex-start">
          <div>
            <div class="row" style="gap:6px"><b>${esc(c.employee)}</b><span class="chip">${esc(c.id)}</span><span class="chip">Grade ${esc(c.grade)} · ${esc(c.city_type)}</span><span class="chip">Policy ${esc(c.version)}</span>${c.needs_dept_head ? '<span class="chip red">Dept head required (§7.3)</span>' : ""}${badge(c.status)}${c.id === S.hrSelectedId ? '<span class="chip teal">Viewing graph</span>' : ""}</div>
            <div style="margin-top:6px;font-size:14.5px">${esc(c.summary)}</div>
            ${c.note ? `<div class="muted" style="font-size:13px;margin-top:3px">${esc(c.note)}</div>` : ""}
            ${c.hr_note ? `<div style="font-size:13px;margin-top:4px;color:var(--teal)"><b>HR note:</b> ${esc(c.hr_note)}</div>` : ""}
            ${(c.receipts && c.receipts.length) ? `<div class="row" style="margin-top:6px;gap:6px">${c.receipts.map(r => `<button type="button" class="receipt-chip" data-view-rec="${esc(r.id)}" data-cid="${esc(c.id)}" data-fname="${esc(r.filename)}">📄 ${esc(r.filename)} (${fmtBytes(r.size)})</button>`).join("")}</div>` : ""}
          </div>
          <div style="text-align:right;white-space:nowrap">
            <div style="font:700 22px var(--serif)">${inr(c.eligible)}</div>
            <div class="muted" style="font-size:12px">of ${inr(c.claimed)} claimed${c.excess ? ` · ${inr(c.excess)} over` : ""}</div>
            <div class="muted" style="font-size:11.5px">${esc(c.created_at || "")}</div>
          </div>
        </div>
        <div class="row" style="margin-top:10px;padding-top:10px;border-top:1px dashed var(--line)">
          <input class="sel hr-note-in" style="flex:1;min-width:160px;padding:6px 10px" placeholder="Optional HR note / reversal reason…" value="${esc(c.hr_note || "")}">
          <button class="btn small" data-inspect-hr="${esc(c.id)}">View graph</button>
          <button class="btn small" data-dec="approved" style="border-color:var(--teal);color:var(--teal)">Approve</button>
          <button class="btn small" data-dec="needs_receipt">Need receipt</button>
          <button class="btn small" data-dec="rejected" style="border-color:var(--danger);color:var(--danger)">Reject</button>
          <button class="btn small" data-add-rec="${esc(c.id)}" title="Upload receipt file(s) to this claim">Attach receipt</button>
          <input type="file" class="hide" data-rec-in="${esc(c.id)}" multiple accept=".pdf,.png,.jpg,.jpeg,.webp">
          ${c.status !== "pending" ? `<button class="btn small" data-undo-hr="${esc(c.id)}" title="Reverse mistaken approval/rejection back to pending">Undo mistake</button><button class="btn small" data-pr-hr="${esc(c.id)}" title="Open a Pull Request for peer review">Open PR</button>` : ""}
        </div>
      </div>`).join("") : `<div class="panel"><p class="muted" style="margin:0">No claims match this filter.</p></div>`}`;

    wireCharts($("#hr-body"));
    $$("[data-hrf]").forEach(b => b.onclick = () => { S.hrFilter = b.dataset.hrf; renderHR(); });
    $("#hr-search").oninput = e => { S.hrQuery = e.target.value; renderHR(); };
    $("#hr-new").onclick = () => openClaimModal();
    $$(".hr-card").forEach(card => card.onclick = e => {
      if (e.target.closest("button,input")) return;
      S.hrSelectedId = card.dataset.cid; renderHR();
    });
    $$("[data-inspect-hr]").forEach(b => b.onclick = () => { S.hrSelectedId = b.dataset.inspectHr; renderHR(); $("#hr-body").scrollIntoView({ behavior: "smooth", block: "start" }); });
    $$("[data-view-rec]").forEach(b => b.onclick = async e => {
      e.stopPropagation();
      const cid = b.dataset.cid, rid = b.dataset.viewRec, fname = b.dataset.fname || "receipt";
      try {
        const headers = S.hrToken ? { "X-HR-Token": S.hrToken } : {};
        const r = await fetch(`/api/hr/claims/${encodeURIComponent(cid)}/receipts/${encodeURIComponent(rid)}`, { headers });
        if (!r.ok) throw new Error(`Could not load receipt (${r.status})`);
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const w = window.open(url, "_blank", "noopener");
        if (!w) {
          const a = document.createElement("a");
          a.href = url; a.download = fname; a.click();
        }
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      } catch (err) { toast(err.message, 4000); }
    });
    $$("[data-add-rec]").forEach(b => b.onclick = e => {
      e.stopPropagation();
      const card = b.closest("[data-cid]");
      const inp = $(`[data-rec-in="${b.dataset.addRec}"]`, card);
      if (inp) inp.click();
    });
    $$("[data-rec-in]").forEach(inp => inp.onchange = async e => {
      const files = [...(e.target.files || [])];
      if (!files.length) return;
      const cid = inp.dataset.recIn;
      const fd = new FormData();
      fd.append("actor", "HR");
      fd.append("receipt_categories", JSON.stringify(files.map(f => guessReceiptCategory(f.name))));
      files.forEach(f => fd.append("receipts", f));
      try {
        const headers = S.hrToken ? { "X-HR-Token": S.hrToken } : {};
        const r = await fetch(`/api/hr/claims/${encodeURIComponent(cid)}/receipts`, { method: "POST", headers, body: fd });
        let res = null; try { res = await r.json(); } catch {}
        if (!r.ok) throw new Error((res && (res.detail || res.message)) || `Upload failed (${r.status})`);
        toast(`Attached ${res.added.length} receipt(s) to ${cid}`);
        S.hrSelectedId = cid;
        await loadHR();
      } catch (err) { toast(err.message, 4000); }
      finally { inp.value = ""; }
    });
    $$("[data-dec]").forEach(b => b.onclick = async () => {
      const card = b.closest("[data-cid]"); const id = card.dataset.cid;
      const note = $(".hr-note-in", card).value;
      try {
        const res = await api(`hr/claims/${encodeURIComponent(id)}/decision`, { status: b.dataset.dec, hr_note: note });
        S.hrData = res.hr; S.hrSelectedId = id; renderHR(); mailToast(res.mail, `${id} marked ${b.dataset.dec.replace("_", " ")}`);
      } catch (e) { toast(e.message, 4000); }
    });
    $$("[data-undo-hr]").forEach(b => b.onclick = async () => {
      const card = b.closest("[data-cid]"); const id = card.dataset.cid;
      const note = $(".hr-note-in", card).value || "Mistake approval/rejection reversed";
      try {
        const res = await api(`hr/claims/${encodeURIComponent(id)}/undo`, { note });
        S.hrData = res.hr; S.hrSelectedId = id; renderHR(); mailToast(res.mail, `Reversed ${id} via ${res.pr.id}`);
      } catch (e) { toast(e.message, 4000); }
    });
    $$("[data-pr-hr]").forEach(b => b.onclick = async () => {
      const card = b.closest("[data-cid]"); const id = card.dataset.cid;
      const note = $(".hr-note-in", card).value || "Requested re-review due to mistaken decision";
      try {
        const res = await api("hr/prs/claim", { claim_id: id, to_status: "pending", reason: note });
        S.hrData = res.hr; S.hrTab = "prs";
        $$("[data-hrtab]").forEach(x => x.setAttribute("aria-pressed", x.dataset.hrtab === "prs"));
        renderHR(); toast(`Opened reversal ${res.pr.id}`);
      } catch (e) { toast(e.message, 4000); }
    });
  } else if (S.hrTab === "prs") {
    const prs = d.prs || [];
    $("#hr-body").innerHTML = `<div class="panel" style="margin-bottom:12px">
      <h3 style="margin-top:0">Pull Requests — Mistake Reversals &amp; Policy Changes</h3>
      <p class="muted" style="margin:0;font-size:13.5px">Review mistaken claim approvals/rejections or proposed Policy v3 changes before merging them live and notifying employees by email.</p>
    </div>
    ${prs.length ? prs.map(pr => `<div class="panel" style="margin-bottom:10px" data-prid="${esc(pr.id)}">
      <div class="row" style="justify-content:space-between;align-items:flex-start">
        <div>
          <div class="row" style="gap:6px"><b>${esc(pr.title)}</b><span class="chip">${esc(pr.id)}</span><span class="chip">${pr.kind === "policy_change" ? "Policy PR" : "Mistake reversal PR"}</span>${badge(pr.status)}</div>
          <div class="muted" style="font-size:13px;margin-top:4px">Requested by <b>${esc(pr.requested_by || "HR")}</b> · ${esc(pr.created_at || "")}</div>
          ${pr.reason ? `<div style="margin-top:6px;font-size:13.5px"><b>Reason:</b> ${esc(pr.reason)}</div>` : ""}
          <ul style="margin:6px 0 0;padding-left:18px;font-size:13px">${(pr.diffs || []).map(df => `<li>${esc(df)}</li>`).join("")}</ul>
          ${pr.review_note ? `<div class="muted" style="font-size:12.5px;margin-top:5px">Reviewed by ${esc(pr.reviewed_by || "HR")} (${esc(pr.reviewed_at || "")}): ${esc(pr.review_note)}</div>` : ""}
        </div>
      </div>
      ${pr.status === "open" ? `<div class="row" style="margin-top:10px;padding-top:10px;border-top:1px dashed var(--line)">
        <input class="sel pr-note-in" style="flex:1;min-width:180px;padding:6px 10px" placeholder="Review note…">
        <button class="btn primary small" data-pr-merge="${esc(pr.id)}">Merge PR &amp; Notify</button>
        <button class="btn small" data-pr-close="${esc(pr.id)}">Close PR</button>
      </div>` : ""}
    </div>`).join("") : `<div class="panel"><p class="muted" style="margin:0">No Pull Requests yet. Click "Open PR" on a claim or "Open Policy PR" in the Policy Editor.</p></div>`}`;

    $$("[data-pr-merge]").forEach(b => b.onclick = async () => {
      const card = b.closest("[data-prid]"); const note = $(".pr-note-in", card).value;
      try {
        const res = await api(`hr/prs/${encodeURIComponent(b.dataset.prMerge)}/merge`, { note });
        S.hrData = res.hr;
        if (res.pr.kind === "policy_change") { S.policy = null; S.version = "v3"; await refreshStatus(); }
        renderHR(); mailToast(res.mail, `Merged ${res.pr.id}`);
      } catch (e) { toast(e.message, 4000); }
    });
    $$("[data-pr-close]").forEach(b => b.onclick = async () => {
      const card = b.closest("[data-prid]"); const note = $(".pr-note-in", card).value;
      try {
        const res = await api(`hr/prs/${encodeURIComponent(b.dataset.prClose)}/close`, { note });
        S.hrData = res.hr; renderHR(); toast(`Closed ${res.pr.id}`);
      } catch (e) { toast(e.message, 4000); }
    });
  } else if (S.hrTab === "policy") {
    const p = d.draft, b2 = d.base_v2;
    S.pdfMeta = {
      source_pdf: p.source_pdf || "",
      custom_clauses: Array.isArray(p.custom_clauses) ? p.custom_clauses : [],
    };
    const numField = (id, lbl, val, v2val) => `<div class="field"><label for="${id}">${lbl} <span class="muted">(v2: ${v2val})</span></label><input id="${id}" type="number" min="0" value="${val}"></div>`;
    $("#hr-body").innerHTML = `<div class="panel">
      <div class="row" style="justify-content:space-between;margin-bottom:10px">
        <div><h3 style="margin:0">Edit &amp; Publish Policy v3</h3><p class="muted" style="margin:2px 0 0;font-size:13px">Upload your company reimbursement PDF or edit limits below. Publishing activates <b>v3</b>, rebuilds RAG search, clears GuardedCache, and sends an email alert.</p></div>
        ${d.v3_active ? `<button class="btn small" id="hr-pol-reset">Revert to v2</button>` : ""}
      </div>

      <div class="panel" style="margin-bottom:14px;background:var(--bg2, rgba(127,127,127,.06))">
        <div class="row" style="justify-content:space-between;flex-wrap:wrap;gap:10px">
          <div>
            <h4 style="margin:0 0 3px">Upload Company Policy PDF</h4>
            <p class="muted" style="margin:0;font-size:12.5px">Automatically extracts meal, cab, hotel, mobile, deadline &amp; approval limits plus custom company clauses into Policy v3.</p>
          </div>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <input id="hr-pdf-file" type="file" accept=".pdf,application/pdf" style="max-width:240px">
            <label style="font-size:12.5px;display:flex;align-items:center;gap:5px;cursor:pointer"><input id="hr-pdf-pub" type="checkbox"> Publish immediately</label>
            <button class="btn primary small" id="hr-pdf-upload">Upload &amp; Extract PDF</button>
          </div>
        </div>
        <div id="hr-pdf-info" style="margin-top:8px;font-size:12.5px">${p.source_pdf ? `<span class="chip teal">Loaded from PDF: ${esc(p.source_pdf)}</span>` : ""}</div>
      </div>

      <div class="row2" style="margin-bottom:8px">
        <div class="field"><label for="hp-company">Company name</label><input id="hp-company" value="${esc(p.company_name || "")}" placeholder="e.g. Acme India Pvt Ltd"></div>
        <div class="field"><label for="hp-reason">Change note / PR reason</label><input id="hp-reason" placeholder="e.g. Uploaded company reimbursement PDF v3"></div>
      </div>

      <div class="grid g2">
        <div>
          <h4 style="margin:6px 0 8px">Meals per day (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-m-A", "Grade A", p.meals_per_day.A, b2.meals_per_day.A)}
            ${numField("hp-m-B", "Grade B", p.meals_per_day.B, b2.meals_per_day.B)}
            ${numField("hp-m-C", "Grade C", p.meals_per_day.C, b2.meals_per_day.C)}
          </div>
          <h4 style="margin:6px 0 8px">Cab per trip — Metro (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-cm-A", "Grade A", p.cab_per_trip.metro.A, b2.cab_per_trip.metro.A)}
            ${numField("hp-cm-B", "Grade B", p.cab_per_trip.metro.B, b2.cab_per_trip.metro.B)}
            ${numField("hp-cm-C", "Grade C", p.cab_per_trip.metro.C, b2.cab_per_trip.metro.C)}
          </div>
          <h4 style="margin:6px 0 8px">Cab per trip — Non-metro (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-cn-A", "Grade A", p.cab_per_trip["non-metro"].A, b2.cab_per_trip["non-metro"].A)}
            ${numField("hp-cn-B", "Grade B", p.cab_per_trip["non-metro"].B, b2.cab_per_trip["non-metro"].B)}
            ${numField("hp-cn-C", "Grade C", p.cab_per_trip["non-metro"].C, b2.cab_per_trip["non-metro"].C)}
          </div>
        </div>
        <div>
          <h4 style="margin:6px 0 8px">Hotel per night — Metro (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-hm-A", "Grade A", p.hotel_per_night.metro.A, b2.hotel_per_night.metro.A)}
            ${numField("hp-hm-B", "Grade B", p.hotel_per_night.metro.B, b2.hotel_per_night.metro.B)}
            ${numField("hp-hm-C", "Grade C", p.hotel_per_night.metro.C, b2.hotel_per_night.metro.C)}
          </div>
          <h4 style="margin:6px 0 8px">Hotel per night — Non-metro (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-hn-A", "Grade A", p.hotel_per_night["non-metro"].A, b2.hotel_per_night["non-metro"].A)}
            ${numField("hp-hn-B", "Grade B", p.hotel_per_night["non-metro"].B, b2.hotel_per_night["non-metro"].B)}
            ${numField("hp-hn-C", "Grade C", p.hotel_per_night["non-metro"].C, b2.hotel_per_night["non-metro"].C)}
          </div>
          <h4 style="margin:6px 0 8px">Mobile &amp; internet per month (₹)</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-mo-A", "Grade A", p.mobile_per_month.A, b2.mobile_per_month.A)}
            ${numField("hp-mo-B", "Grade B", p.mobile_per_month.B, b2.mobile_per_month.B)}
            ${numField("hp-mo-C", "Grade C", p.mobile_per_month.C, b2.mobile_per_month.C)}
          </div>
          <h4 style="margin:6px 0 8px">Process &amp; approval thresholds</h4>
          <div class="row2" style="grid-template-columns:repeat(3,1fr)">
            ${numField("hp-dept", "Dept head above (₹)", p.dept_head_above, b2.dept_head_above)}
            ${numField("hp-rec", "Receipt above (₹)", p.receipt_above, b2.receipt_above)}
            ${numField("hp-days", "Submit within (days)", p.submit_within_days, b2.submit_within_days)}
            ${numField("hp-pay", "Payout (working days)", p.payout_working_days, b2.payout_working_days)}
            ${numField("hp-air", "Air advance (days)", p.air_advance_days ?? 7, b2.air_advance_days ?? 7)}
          </div>
        </div>
      </div>

      <div id="hr-pdf-clauses" style="margin-top:8px">${S.pdfMeta.custom_clauses.length ? `<div class="banner"><b>Extracted Company Clauses (${S.pdfMeta.custom_clauses.length}):</b> ${S.pdfMeta.custom_clauses.map(c => esc(c[0] + " " + c[1])).join(" · ")}</div>` : ""}</div>

      <div class="row" style="margin-top:10px">
        <button class="btn primary" id="hr-pol-save">Publish Policy v3 &amp; Notify</button>
        <button class="btn" id="hr-pol-pr">Open Policy PR (for review)</button>
        <button class="btn" id="hr-pol-diff">View in Policy Library</button>
      </div>
    </div>`;

    const applyDraftToForm = (np) => {
      if (np.company_name !== undefined) $("#hp-company").value = np.company_name || "";
      ["A", "B", "C"].forEach(g => {
        $("#hp-m-" + g).value = np.meals_per_day[g];
        $("#hp-cm-" + g).value = np.cab_per_trip.metro[g];
        $("#hp-cn-" + g).value = np.cab_per_trip["non-metro"][g];
        $("#hp-hm-" + g).value = np.hotel_per_night.metro[g];
        $("#hp-hn-" + g).value = np.hotel_per_night["non-metro"][g];
        $("#hp-mo-" + g).value = np.mobile_per_month[g];
      });
      $("#hp-dept").value = np.dept_head_above;
      $("#hp-rec").value = np.receipt_above;
      $("#hp-days").value = np.submit_within_days;
      $("#hp-pay").value = np.payout_working_days;
      $("#hp-air").value = np.air_advance_days ?? 7;
      S.pdfMeta = {
        source_pdf: np.source_pdf || "",
        custom_clauses: Array.isArray(np.custom_clauses) ? np.custom_clauses : [],
      };
      $("#hr-pdf-clauses").innerHTML = S.pdfMeta.custom_clauses.length
        ? `<div class="banner"><b>Extracted Company Clauses (${S.pdfMeta.custom_clauses.length}):</b> ${S.pdfMeta.custom_clauses.map(c => esc(c[0] + " " + c[1])).join(" · ")}</div>`
        : "";
    };

    $("#hr-pdf-upload").onclick = async () => {
      const inp = $("#hr-pdf-file");
      const file = inp && inp.files && inp.files[0];
      if (!file) { toast("Choose a .pdf file first"); return; }
      const btn = $("#hr-pdf-upload");
      const pub = Boolean($("#hr-pdf-pub").checked);
      btn.disabled = true; btn.textContent = "Extracting…";
      try {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("publish", pub ? "true" : "false");
        const headers = S.hrToken ? { "X-HR-Token": S.hrToken } : {};
        const r = await fetch("/api/hr/policy/upload-pdf", { method: "POST", headers, body: fd });
        let res = null; try { res = await r.json(); } catch {}
        if (!r.ok) throw new Error((res && (res.detail || res.message)) || `Upload failed (${r.status})`);
        applyDraftToForm(res.draft);
        $("#hr-pdf-info").innerHTML = `<span class="chip teal">Extracted ${res.pages} page(s) (${res.extracted_chars} chars) via ${esc(res.method)}</span> ${res.diffs && res.diffs.length ? `<span class="muted">${res.diffs.length} change(s): ${esc(res.diffs.slice(0, 4).join("; "))}${res.diffs.length > 4 ? "…" : ""}</span>` : `<span class="muted">No numeric limit changes detected vs current draft (custom clauses extracted if present).</span>`}`;
        if (pub) {
          S.hrData = res.hr; S.policy = null; S.version = "v3";
          await refreshStatus(); renderHR();
          mailToast(res.mail, `Published Policy v3 from ${res.filename}!`);
        } else {
          toast(`Extracted policy from ${res.filename} — review & click Publish Policy v3`);
        }
      } catch (e) { toast(e.message, 4500); }
      finally { if ($("#hr-pdf-upload")) { $("#hr-pdf-upload").disabled = false; $("#hr-pdf-upload").textContent = "Upload & Extract PDF"; } }
    };

    const readPatch = () => ({
      company_name: $("#hp-company").value.trim(),
      source_pdf: S.pdfMeta.source_pdf || "",
      custom_clauses: S.pdfMeta.custom_clauses || [],
      meals_per_day: { A: +$("#hp-m-A").value, B: +$("#hp-m-B").value, C: +$("#hp-m-C").value },
      cab_per_trip: {
        metro: { A: +$("#hp-cm-A").value, B: +$("#hp-cm-B").value, C: +$("#hp-cm-C").value },
        "non-metro": { A: +$("#hp-cn-A").value, B: +$("#hp-cn-B").value, C: +$("#hp-cn-C").value },
      },
      hotel_per_night: {
        metro: { A: +$("#hp-hm-A").value, B: +$("#hp-hm-B").value, C: +$("#hp-hm-C").value },
        "non-metro": { A: +$("#hp-hn-A").value, B: +$("#hp-hn-B").value, C: +$("#hp-hn-C").value },
      },
      mobile_per_month: { A: +$("#hp-mo-A").value, B: +$("#hp-mo-B").value, C: +$("#hp-mo-C").value },
      dept_head_above: +$("#hp-dept").value, receipt_above: +$("#hp-rec").value,
      submit_within_days: +$("#hp-days").value, payout_working_days: +$("#hp-pay").value,
      air_advance_days: +$("#hp-air").value,
    });
    $("#hr-pol-save").onclick = async () => {
      try {
        const res = await api("hr/policy", readPatch());
        S.hrData = res.hr; S.policy = null; S.version = "v3";
        await refreshStatus(); renderHR();
        mailToast(res.mail, "Policy v3 published!");
      } catch (e) { toast(e.message, 4000); }
    };
    $("#hr-pol-pr").onclick = async () => {
      try {
        const res = await api("hr/prs/policy", { patch: readPatch(), reason: $("#hp-reason").value || "Proposed Policy v3 update" });
        S.hrData = res.hr; S.hrTab = "prs";
        $$("[data-hrtab]").forEach(x => x.setAttribute("aria-pressed", x.dataset.hrtab === "prs"));
        renderHR(); toast(`Opened ${res.pr.id}`);
      } catch (e) { toast(e.message, 4000); }
    };
    $("#hr-pol-diff").onclick = () => { S.policy = null; tab("policy"); };
    if ($("#hr-pol-reset")) $("#hr-pol-reset").onclick = async () => {
      try {
        const res = await api("hr/policy/reset", {});
        S.hrData = res.hr; S.policy = null; S.version = "v2";
        await refreshStatus(); renderHR(); mailToast(res.mail, "Reverted to Policy v2");
      } catch (e) { toast(e.message, 4000); }
    };
  } else {
    const ec = d.email_config || {};
    const outbox = d.outbox || [];
    const mailBadge = st => ({
      sent: `<span class="chip teal">Sent</span>`,
      not_sent: `<span class="chip amber">Outbox (not configured)</span>`,
      failed: `<span class="chip red">Failed</span>`,
      skipped: `<span class="chip">Skipped</span>`,
    }[st] || `<span class="chip">${esc(st)}</span>`);
    const modeLabel = { webhook: "HTTPS Webhook", brevo: "Brevo HTTPS API", resend: "Resend HTTPS API", smtp: "SMTP" }[ec.mode] || "";
    $("#hr-body").innerHTML = `<div class="grid g2">
      <div class="panel">
        <h3 style="margin-top:0">Email Delivery Settings</h3>
        <p class="muted" style="font-size:13px;margin-top:0">Use an <b>HTTPS email transport</b> (works on Render free tier where SMTP ports 25/465/587 are blocked) or standard SMTP locally. ${ec.configured ? `<b style="color:var(--teal)">Active: ${esc(modeLabel || "Configured")}.</b>` : "Currently logging to Outbox with 1-click Mail App links."}</p>
        <div class="field"><label for="em-webhook">HTTPS Webhook URL (e.g. Google Apps Script /exec)</label><input id="em-webhook" value="${esc(ec.webhook_url || "")}" placeholder="https://script.google.com/macros/s/…/exec"></div>
        <div class="row2">
          <div class="field"><label for="em-wsec">Webhook Secret (optional)</label><input id="em-wsec" type="password" placeholder="${ec.webhook_secret_set ? "Saved (leave blank to keep)" : "Optional secret"}"></div>
          <div class="field"><label for="em-brevo">Brevo API Key (HTTPS)</label><input id="em-brevo" type="password" placeholder="${ec.brevo_set ? "Saved (leave blank to keep)" : "xkeysib-…"}"></div>
        </div>
        <div class="field"><label for="em-resend">Resend API Key (HTTPS)</label><input id="em-resend" type="password" placeholder="${ec.resend_set ? "Saved (leave blank to keep)" : "re_…"}"></div>
        <details style="margin:6px 0 12px;font-size:12.5px"><summary style="cursor:pointer;color:var(--teal);font-weight:600">Free Gmail HTTPS setup (Google Apps Script, 1 min)</summary>
          <p class="muted" style="margin:6px 0">Create a project at <code>script.google.com</code>, deploy as <b>Web app</b> (Execute as: Me, Who has access: Anyone), and paste the <code>/exec</code> URL above (or in Render's <code>EMAIL_WEBHOOK_URL</code> env var):</p>
          <pre style="background:var(--bg);padding:8px;border-radius:8px;overflow:auto;font-size:11.5px">function doPost(e){
  var d=JSON.parse(e.postData.contents);
  MailApp.sendEmail(d.to.join(","),d.subject,d.body);
  return ContentService.createTextOutput('{"ok":true}');
}</pre>
        </details>
        <div class="row2">
          <div class="field"><label for="em-host">SMTP Host (local / paid hosts)</label><input id="em-host" value="${esc(ec.host || "")}" placeholder="smtp.gmail.com"></div>
          <div class="field"><label for="em-port">Port</label><input id="em-port" type="number" value="${ec.port || 465}"></div>
        </div>
        <div class="row2">
          <div class="field"><label for="em-user">SMTP Username</label><input id="em-user" value="${esc(ec.user || "")}" placeholder="you@gmail.com"></div>
          <div class="field"><label for="em-pass">SMTP Password / App Password</label><input id="em-pass" type="password" placeholder="${ec.pass_set ? "Saved (leave blank to keep)" : "App password"}"></div>
        </div>
        <div class="field"><label for="em-from">From Address</label><input id="em-from" value="${esc(ec.sender || "")}" placeholder="hr@company.com"></div>
        <div class="field"><label for="em-not">HR &amp; Policy Notify List (comma-separated)</label><input id="em-not" value="${esc(ec.notify_emails || "")}" placeholder="hr@company.com, team@company.com"></div>
        <div class="field"><label for="em-test">Send Test Email To (optional)</label><input id="em-test" type="email" placeholder="your-email@example.com"></div>
        <button class="btn primary" id="em-save">Save Email Settings</button>
      </div>
      <div class="panel">
        <h3 style="margin-top:0">Notification Outbox (${outbox.length})</h3>
        ${outbox.length ? outbox.map(m => `<div style="padding:8px 0;border-top:1px dashed var(--line);font-size:13px">
          <div class="row" style="justify-content:space-between"><b>${esc(m.subject)}</b>${mailBadge(m.status)}</div>
          <div class="muted" style="font-size:12px">To: ${esc((m.to || []).join(", ") || "none")} · ${esc(m.ts || "")}</div>
          <div class="muted" style="font-size:12px">${esc(m.reason || "")}</div>
          <div class="row" style="margin-top:4px"><a class="btn small" href="${esc(m.mailto || "#")}">Open in Mail App</a></div>
        </div>`).join("") : `<p class="muted">No notifications yet. Submit or review a claim or publish Policy v3 to generate notifications.</p>`}
      </div>
    </div>`;
    $("#em-save").onclick = async () => {
      try {
        const res = await api("hr/email-settings", {
          host: $("#em-host").value, port: +$("#em-port").value || 465,
          user: $("#em-user").value, password: $("#em-pass").value,
          sender: $("#em-from").value, notify_emails: $("#em-not").value,
          webhook_url: $("#em-webhook").value, webhook_secret: $("#em-wsec").value,
          brevo_api_key: $("#em-brevo").value, resend_api_key: $("#em-resend").value,
          test_to: $("#em-test").value.trim() || null,
        });
        S.hrData = res.hr; renderHR();
        if (res.test) mailToast(res.test, "Email settings saved");
        else toast("Email settings saved");
      } catch (e) { toast(e.message, 4000); }
    };
  }
}
$$("[data-hrtab]").forEach(b => b.onclick = () => {
  S.hrTab = b.dataset.hrtab;
  $$("[data-hrtab]").forEach(x => x.setAttribute("aria-pressed", x === b));
  renderHR();
});

/* ---------------------------------------------------------------- Analytics */
function hbars(rows, key, fmt, color, hlName) {
  const mx = Math.max(...rows.map(r => r[key]), 1e-12), W = 520, L = 90, H = 26;
  return `<svg viewBox="0 0 ${W} ${rows.length * H + 4}" width="100%" role="img" aria-label="${key} by configuration">${rows.map((r, i) => {
    const w = (W - L - 84) * r[key] / mx; const hl = r.config === hlName;
    return `<text x="0" y="${i * H + 17}" ${hl ? 'style="fill:var(--ink);font-weight:700"' : ""}>${esc(r.config)}</text><rect x="${L}" y="${i * H + 5}" width="${Math.max(w, 1)}" height="14" rx="4" fill="${hl ? color : color}" opacity="${hl ? 1 : .55}"/><text x="${L + w + 6}" y="${i * H + 17}">${fmt(r[key])}</text>`; }).join("")}</svg>`;
}
async function loadAnalytics() {
  const out = $("#aout"); out.innerHTML = `<p class="muted">Loading…</p>`;
  let d; try { d = await api("eval?split=" + S.split); } catch (e) { out.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  renderAnalytics(d, false);
}
function renderAnalytics(d, fresh) {
  const out = $("#aout"); const rows = d.rows || [];
  if (!rows.length) { out.innerHTML = `<div class="banner">No results found yet. Run <span class="mono">python scripts/run_eval.py</span> or press Re-run.</div>`; return; }
  const base = rows.find(r => r.config === "baseline"), full = rows.find(r => r.config === "full") || rows[rows.length - 1];
  const validity = d.validity || { valid: Boolean(base && base.llm_calls > 0 && base.answer_acc > 0), reason: "Baseline run incomplete, re-run." };
  const valid = validity.valid;
  const verdict = d.verdict || {};
  const bd = (d.breakdown || []).filter(r => r.baseline > 0 || r.optimised > 0);
  const mxb = Math.max(...bd.map(r => Math.max(r.baseline, r.optimised)), 1e-12);
  const cs = d.cache_safety || [];
  const palette = ["#0f8a7a", "#f2a33a", "#3b82f6", "#8b5cf6", "#ec4899", "#14b8a6", "#f59e0b", "#64748b", "#94a3b8"];
  const pieOpt = bd.filter(r => r.optimised > 0).map((r, i) => ({ label: r.category.replace(/_/g, " "), value: r.optimised, fmt: inrCost(r.optimised), color: palette[i % palette.length] }));
  const pieBase = bd.filter(r => r.baseline > 0).map((r, i) => ({ label: r.category.replace(/_/g, " "), value: r.baseline, fmt: inrCost(r.baseline), color: palette[i % palette.length] }));
  const csNaive = cs.find(x => x.cache === "naive");
  const csGuarded = cs.find(x => x.cache === "guarded");
  const pieSafety = csNaive ? [
    { label: "Guarded correct", value: csGuarded ? csGuarded.correct : 0, fmt: `${csGuarded ? csGuarded.correct : 0} pairs`, color: "#0f8a7a" },
    { label: "Naive wrong reuses", value: csNaive.wrong_reuses, fmt: `${csNaive.wrong_reuses} pairs`, color: "#b42318" },
    { label: "Guarded missed", value: csGuarded ? csGuarded.missed_reuses : 0, fmt: `${csGuarded ? csGuarded.missed_reuses : 0} pairs`, color: "#f2a33a" },
  ].filter(x => x.value > 0) : [];
  const ASSUMED_CATS = new Set(["infra_share", "ingestion_share", "infra", "ingestion"]);
  const scal = d.scalability;

  out.innerHTML = `
    <!-- 1. Verdict Banner -->
    <div class="banner" style="border-left:4px solid ${valid ? "var(--teal)" : "var(--danger)"}">
      <div style="font:700 17px var(--serif);margin-bottom:4px">${esc(verdict.headline || (valid ? "Evaluation valid" : validity.reason))}</div>
      <div class="muted" style="font-size:13.5px;line-height:1.5">
        <div>${esc(verdict.cost_sentence || "")}</div>
        <div>${esc(verdict.acc_sentence || "")}</div>
        <div>${esc(verdict.cache_sentence || "")}</div>
      </div>
    </div>

    <!-- 3. KPI Cards -->
    <div class="grid g4" style="margin-top:12px">
      <div class="panel stat"><small>Variable cost saved</small><b style="color:var(--teal)">${valid ? `${full.saving_var_pct.toFixed(1)}%` : "—"}</b><span>${valid ? `${inrCost(full.var_cost_per_conv)} vs ${inrCost(base.var_cost_per_conv)} baseline` : "Withheld (incomplete baseline)"} · Changes per query</span></div>
      <div class="panel stat"><small>Fully loaded saved</small><b>${valid ? `${full.saving_total_pct.toFixed(1)}%` : "—"}</b><span>${valid ? `${inrCost(full.total_cost_per_conv)} incl. hosting` : "Withheld"} · Adds infra &amp; ingestion assumptions</span></div>
      <div class="panel stat"><small>Answer accuracy</small><b>${(full.answer_acc * 100).toFixed(1)}%</b><span>${valid ? `${full.acc_delta_pts >= 0 ? "+" : ""}${full.acc_delta_pts.toFixed(1)} pts vs baseline` : "Baseline 0% (incomplete)"} · Quality held</span></div>
      <div class="panel stat"><small>Model calls &amp; cache</small><b>${full.llm_calls}</b><span>${valid ? `vs ${base.llm_calls} baseline · ` : ""}${full.cache_hits} cache hits · Calls avoided</span></div>
    </div>

    <!-- 4. Per-Query Cost Breakdown (Baseline vs Optimised) -->
    <div class="grid g2" style="margin-top:12px">
      ${bd.length ? `<div class="panel"><h3>Per-query cost breakdown (measured vs assumed)</h3>${bd.map(r => {
        const isAssumed = ASSUMED_CATS.has(r.category.toLowerCase());
        return `<div class="bar" style="grid-template-columns:145px 1fr 84px"><span>${esc(r.category.replace(/_/g, " "))} <small class="muted">(${isAssumed ? "assumed" : "measured"})</small></span><div><div class="track" style="margin-bottom:2px"><div class="fill" style="width:${100 * r.baseline / mxb}%;background:var(--muted)"></div></div><div class="track"><div class="fill" style="width:${100 * r.optimised / mxb}%;background:var(--teal)"></div></div></div><span>${inrCost(r.baseline)}<br>${inrCost(r.optimised)}</span></div>`;
      }).join("")}<p class="muted" style="font-size:12px;margin:8px 0 0"><i class="sw" style="background:var(--muted)"></i>baseline <i class="sw" style="background:var(--teal);margin-left:10px"></i>optimised</p></div>` : `<div class="panel"><h3>Per-query cost breakdown</h3><p class="muted">No breakdown table in report.</p></div>`}
      ${bd.length ? `<div class="panel"><div class="row" style="justify-content:space-between;margin-bottom:8px"><h3 style="margin:0">Cost share pie chart (₹)</h3><div class="seg"><button data-pie="opt" aria-pressed="true">Optimised</button><button data-pie="base" aria-pressed="false">Baseline</button></div></div><div id="pie-cost">${donutChart(pieOpt, inrCost(full.total_cost_per_conv), "optimised")}</div></div>` : ""}
    </div>

    <!-- 5. What Each Optimisation Contributed (Savings + Accuracy side-by-side) -->
    <div class="panel" style="margin-top:12px"><h3>What each optimisation contributed (savings alongside accuracy)</h3>
      <div style="overflow-x:auto"><table><tr><th>Config</th><th>Var ₹/conv</th><th>Var Saved</th><th>Loaded ₹/conv</th><th>Accuracy</th><th>Δ pts</th><th>Success</th><th>Cache hits</th><th>LLM calls</th></tr>
        ${rows.map(r => `<tr class="${r.config === "full" ? "hl" : ""}"><td>${esc(r.config)}</td><td>${inrCost(r.var_cost_per_conv)}</td><td>${valid ? `${r.saving_var_pct.toFixed(1)}%` : "—"}</td><td>${inrCost(r.total_cost_per_conv)}</td><td>${(r.answer_acc * 100).toFixed(1)}%</td><td>${valid ? `${r.acc_delta_pts >= 0 ? "+" : ""}${r.acc_delta_pts.toFixed(1)}` : "—"}</td><td>${(r.conv_success * 100).toFixed(0)}%</td><td>${r.cache_hits}</td><td>${r.llm_calls}</td></tr>`).join("")}
      </table></div>
    </div>

    <!-- 6. Quality Report & Failure Handling -->
    <div class="panel" style="margin-top:12px"><h3>Quality report &amp; failure handling</h3>
      <div class="grid g4">
        <div><small class="muted">Answer accuracy</small><div><b>${(full.answer_acc * 100).toFixed(1)}%</b></div></div>
        <div><small class="muted">Conversation success</small><div><b>${(full.conv_success * 100).toFixed(0)}%</b></div></div>
        <div><small class="muted">Grounding</small><div><b>Policy clause cited</b></div></div>
        <div><small class="muted">When the model fails</small><div class="muted" style="font-size:12.5px">Bounded retries → rule-engine fallback → HR escalation</div></div>
      </div>
    </div>

    <!-- 7. Cache-Safety Panel -->
    <div class="grid g2" style="margin-top:12px">
      ${cs.length ? `<div class="panel"><h3>Cache safety on look-alike questions</h3>${cs.map(c => `<div class="bar" style="grid-template-columns:70px 1fr 120px"><span><b>${esc(c.cache)}</b></span><div class="track"><div class="fill" style="width:${100 * c.wrong_reuses / Math.max(1, c.wrong_reuses + c.correct + c.missed_reuses)}%;background:var(--danger)"></div></div><span>${c.wrong_reuses} wrong · ${c.correct} right</span></div>`).join("")}<p class="muted" style="font-size:12.5px;margin:8px 0 0"><b>Why check facts + similarity?</b> Two employees asking the same question with different grade, city, or amount need different limits—similarity alone would hand out the wrong limit.</p></div>` : ""}
      ${pieSafety.length ? `<div class="panel"><h3>Cache safety breakdown</h3>${donutChart(pieSafety, `${csNaive ? csNaive.wrong_reuses : 0} naive wrong`, `${csGuarded ? csGuarded.wrong_reuses : 0} guarded wrong`)}</div>` : ""}
    </div>

    <!-- 8. Scalability Evidence -->
    <div class="panel" style="margin-top:12px"><h3>Scalability evidence (measured p50 / p95 latency &amp; cost)</h3>
      ${scal && scal.points && scal.points.length ? `<div style="overflow-x:auto"><table><tr><th>Conversations</th><th>Turns</th><th>p50 (ms)</th><th>p95 (ms)</th><th>Var cost / conv</th></tr>${scal.points.map(p => `<tr><td>${p.conversations}</td><td>${p.turns}</td><td>${p.p50_ms}</td><td>${p.p95_ms}</td><td>${inrCost(p.var_cost_per_conv)}</td></tr>`).join("")}</table></div>` : `<p class="muted">Not measured yet. Run <span class="mono">python scripts/bench_scalability.py</span> to measure.</p>`}
    </div>

    <!-- 9. Rupee Simulator -->
    <div class="panel" style="margin-top:12px">
      <div class="row" style="justify-content:space-between"><h3>Monthly Rupee Simulator (1 USD = ₹${S.inrRate})</h3><span class="muted" id="sim-q-lbl" style="font-size:13px">10,000 conversations / month</span></div>
      <input id="sim-q" type="range" min="1000" max="100000" step="1000" value="10000" style="width:100%;margin:6px 0 12px">
      <div class="grid g4" id="sim-out"></div>
    </div>

    <!-- 10. How to Read This Page & 11. Security/PII Guardrails -->
    <div class="grid g2" style="margin-top:12px">
      <div class="panel"><h3>How to read this page</h3><p class="muted" style="font-size:12.5px;line-height:1.5"><b>Variable cost:</b> per-query LLM + retrieval spend. <b>Fully loaded:</b> adds assumed infra &amp; ingestion shares. <b>Cache hit:</b> reused verified answer. <b>Honest limits:</b> 13-clause synthetic policy; placeholder unit prices.</p></div>
      <div class="panel"><h3>Security &amp; PII guardrails</h3><p class="muted" style="font-size:12.5px"><b>Not implemented yet.</b> No PII redaction or guardrail metrics are collected in this version.</p></div>
    </div>

    <div class="row" style="margin-top:14px">
      <select id="eval-limit" class="sel" title="Conversations to evaluate">
        <option value="10" selected>10 conversations (fast)</option>
        <option value="20">20 conversations</option>
        <option value="0">All conversations</option>
      </select>
      <button class="btn primary" id="rerun-fast">Run live (baseline vs full)</button>
      <button class="btn" id="rerun">Re-run all 7 configs</button>
      <span class="muted" style="font-size:13px">${d.conversations ? `${d.conversations} conversations, ${d.turns} turns. ` : ""}${fresh ? "Saved to results report." : "Showing the saved report."} Data is synthetic.</span>
    </div>`;

  const updSim = () => {
    const q = +$("#sim-q").value;
    $("#sim-q-lbl").textContent = `${q.toLocaleString("en-IN")} conversations / month`;
    if (!valid) {
      $("#sim-out").innerHTML = `<div class="muted">Simulator withheld until baseline run is valid.</div>`;
      return;
    }
    const bMo = base.var_cost_per_conv * q, oMo = full.var_cost_per_conv * q, sMo = bMo - oMo;
    $("#sim-out").innerHTML = `
      <div><small class="muted">Baseline / mo</small><div style="font:700 20px var(--serif)">${inrCost(bMo)}</div></div>
      <div><small class="muted">Optimised / mo</small><div style="font:700 20px var(--serif);color:var(--teal)">${inrCost(oMo)}</div></div>
      <div><small class="muted">Saved / mo</small><div style="font:700 20px var(--serif);color:var(--teal)">${inrCost(sMo)}</div></div>
      <div><small class="muted">Saved / year</small><div style="font:700 20px var(--serif)">${inrCost(sMo * 12)}</div></div>`;
  };
  $("#sim-q").oninput = updSim; updSim();

  $$("[data-pie]").forEach(btn => btn.onclick = () => {
    $$("[data-pie]").forEach(x => x.setAttribute("aria-pressed", x === btn));
    const isOpt = btn.dataset.pie === "opt";
    $("#pie-cost").innerHTML = donutChart(isOpt ? pieOpt : pieBase, inrCost(isOpt ? full.total_cost_per_conv : base.total_cost_per_conv), isOpt ? "optimised" : "baseline");
    wireCharts($("#pie-cost"));
  });
  wireCharts(out);

  async function runEvalBtn(btn, only, defaultText) {
    const limit = +($("#eval-limit")?.value || 10);
    if (S.status && !S.status.mock) {
      const cfgCount = only ? only.length : 7;
      const ok = confirm(`Run ${cfgCount} configuration(s) on ${limit || "all"} ${S.split} conversations using ${S.status.provider_label} (${S.status.small_model} / ${S.status.large_model})?`);
      if (!ok) return;
    }
    btn.disabled = true; btn.textContent = "Running…";
    try {
      const payload = { split: S.split, confirm: true, ...(only ? { only } : {}), ...(limit ? { limit } : {}) };
      const r = await api("eval/run", payload);
      renderAnalytics(r, true); toast("Evaluation complete and saved");
    } catch (e) { toast(e.message, 5000); btn.disabled = false; btn.textContent = defaultText; }
  }
  $("#rerun-fast").onclick = () => runEvalBtn($("#rerun-fast"), ["baseline", "full"], "Run live (baseline vs full)");
  $("#rerun").onclick = () => runEvalBtn($("#rerun"), null, "Re-run all 7 configs");
}
$$("[data-split]").forEach(b => b.onclick = () => { S.split = b.dataset.split; $$("[data-split]").forEach(x => x.setAttribute("aria-pressed", x === b)); loadAnalytics(); });

/* ---------------------------------------------------------------- Policy */
async function loadPolicy() {
  if (!S.policy) { try { S.policy = await api("policy"); } catch (e) { $("#pclauses").innerHTML = esc(e.message); return; } }
  if (!S.pv || !S.policy.versions[S.pv]) S.pv = S.policy.active;
  $("#pver").innerHTML = Object.keys(S.policy.versions).map(v => `<button data-v="${v}" aria-pressed="${v === S.pv}">${v} · from ${S.policy.effective[v]}</button>`).join("");
  $$("#pver button").forEach(b => b.onclick = () => { S.pv = b.dataset.v; $$("#pver button").forEach(x => x.setAttribute("aria-pressed", x === b)); renderPolicy(); });
  $("#psearch").oninput = renderPolicy;
  renderPolicy();
}
function wordDiff(a, b) {
  const x = a.split(/(\s+)/), y = b.split(/(\s+)/); const n = x.length, m = y.length; const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  let i = 0, j = 0, o = ""; while (i < n && j < m) { if (x[i] === y[j]) { o += esc(x[i]); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) { o += `<del>${esc(x[i])}</del>`; i++; } else { o += `<ins>${esc(y[j])}</ins>`; j++; } }
  while (i < n) o += `<del>${esc(x[i++])}</del>`; while (j < m) o += `<ins>${esc(y[j++])}</ins>`; return o;
}
function renderPolicy() {
  const P = S.policy; if (!P) return; const q = $("#psearch").value.trim().toLowerCase();
  const hit = c => !q || (c.id + " " + c.title + " " + c.text).toLowerCase().includes(q);
  const hi = s => { s = esc(s); if (!q) return s; const re = new RegExp("(" + q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/&/g, "&amp;") + ")", "ig"); return s.replace(re, "<mark>$1</mark>"); };
  const list = P.versions[S.pv].filter(hit);
  $("#pclauses").innerHTML = list.length ? list.map(c => `<div class="clause" id="cl-${c.id}"><h4><span>${c.id}</span>${hi(c.title)}</h4><div class="muted">${hi(c.text)}</div></div>`).join("") : `<p class="muted">No clause matches "${esc(q)}".</p>`;
  const diffLbl = P.diff_pair ? `What changed from ${esc(P.diff_pair[0])} to ${esc(P.diff_pair[1])}` : "What changed from v1 to v2";
  $("#pchanges").innerHTML = P.changes.length ? `<div class="panel" style="margin-bottom:12px"><h3>${diffLbl}</h3>${P.changes.map(c => `<div class="clause"><h4><span>${c.id}</span>${esc(c.title)}</h4><div>${wordDiff(c.old, c.new)}</div></div>`).join("")}<p class="muted" style="font-size:12.5px;margin:6px 0 0">Cached answers are tied to a policy version, so this change can never serve an old limit.</p></div>` : "";
}

/* ---------------------------------------------------------------- Settings (Admin only) */
function renderAdminLock(hintUser = "admin", errMsg = "") {
  if ($("#settings-panel")) $("#settings-panel").style.display = "none";
  if ($("#admin-logout")) $("#admin-logout").style.display = "none";
  $("#settings-lock").innerHTML = `<div class="panel" style="max-width:460px">
    <h3>Admin Sign In Required</h3>
    <p class="muted" style="font-size:13px;margin:0 0 12px">Configured via <code>ADMIN_USER</code> and <code>ADMIN_PASSWORD</code> in <code>.env</code>.</p>
    ${errMsg ? `<div class="banner">${esc(errMsg)}</div>` : ""}
    <form id="adm-login-form">
      <div class="field"><label for="adm-u">Admin Username</label><input id="adm-u" value="${esc(hintUser || "admin")}" autocomplete="username"></div>
      <div class="field"><label for="adm-p">Admin Password</label><input id="adm-p" type="password" autocomplete="current-password" placeholder="Default: policypaisa-admin"></div>
      <button class="btn primary" type="submit">Unlock Settings</button>
    </form>
  </div>`;
  $("#adm-login-form").onsubmit = async e => {
    e.preventDefault();
    try {
      const res = await api("admin/login", { username: $("#adm-u").value, password: $("#adm-p").value });
      S.adminToken = res.token;
      try { sessionStorage.setItem("pp-adm-tok", res.token); } catch {}
      S.status = res.status;
      toast("Admin Settings unlocked");
      fillSettings();
    } catch (err) { renderAdminLock($("#adm-u").value, err.message); }
  };
}

async function fillSettings() {
  if (!S.adminToken) {
    try { const a = await api("admin/auth"); renderAdminLock(a.hint_user || "admin"); }
    catch { renderAdminLock("admin"); }
    return;
  }
  try {
    const a = await api("admin/auth");
    if (!a.authenticated) {
      S.adminToken = ""; try { sessionStorage.removeItem("pp-adm-tok"); } catch {}
      renderAdminLock(a.hint_user || "admin");
      return;
    }
  } catch { renderAdminLock("admin"); return; }

  $("#settings-lock").innerHTML = "";
  if ($("#settings-panel")) $("#settings-panel").style.display = "";
  if ($("#admin-logout")) $("#admin-logout").style.display = "";

  const st = S.status; if (!st) return;
  $("#sprov").innerHTML = `<option value="mock">Mock (offline demo, no key)</option>` + Object.entries(st.providers).map(([k, v]) => `<option value="${k}">${esc(v.label)}</option>`).join("");
  $("#sprov").value = st.provider; $("#surl").value = st.base_url; $("#ssmall").value = st.small_model.endsWith("-model-name") ? "" : st.small_model; $("#slarge").value = st.large_model.endsWith("-model-name") ? "" : st.large_model;
  const p = st.prices; $("#spsi").value = p.small.in; $("#spso").value = p.small.out; $("#splai").value = p.large.in; $("#splao").value = p.large.out;
  if ($("#sinrrate")) $("#sinrrate").value = st.usd_to_inr || S.inrRate || 85;
  $("#skey").value = ""; $("#skeynote").textContent = st.key_set ? "A key is set on the server. Leave empty to keep it." : (st.mock ? "Not needed in mock mode." : "No key set yet.");
  const e = st.embedder;
  $("#embinfo").innerHTML = `<table><tr><td>Model</td><td><b>${esc(e.model_id || e.name)}</b></td></tr><tr><td>Dimensions</td><td>${e.dim}</td></tr><tr><td>Requested</td><td>${esc(e.requested || "")}</td></tr></table>`
    + (e.fallback_reason ? `<div class="banner" style="margin-top:10px">Using the hash embedder because ${esc(e.fallback_reason)}. It is weak on synonyms. Run <span class="mono">pip install sentence-transformers</span> and restart for real semantic search.</div>` : `<p class="muted">Semantic embeddings run locally: no per-query API fee.</p>`);
  $("#modeinfo").textContent = st.mock ? "Demo mode. Replies are simulated offline. Rules, retrieval, cache and cost tracking all run for real. Add a key to use a real model." : `Live: ${st.provider_label}. Small model ${st.small_model}, large model ${st.large_model}.`;
  $("#sprov").onchange = () => { const v = st.providers[$("#sprov").value]; if (v) $("#surl").value = v.base_url; };
}
if ($("#admin-logout")) $("#admin-logout").onclick = async () => {
  await api("admin/logout", {}).catch(() => {});
  S.adminToken = ""; try { sessionStorage.removeItem("pp-adm-tok"); } catch {}
  toast("Settings locked");
  fillSettings();
};
async function saveSettings() {
  const body = { provider: $("#sprov").value, base_url: $("#surl").value, api_key: $("#skey").value, small_model: $("#ssmall").value, large_model: $("#slarge").value,
    usd_to_inr: $("#sinrrate") && $("#sinrrate").value !== "" ? +$("#sinrrate").value : null,
    prices: { small: { in: $("#spsi").value, out: $("#spso").value }, large: { in: $("#splai").value, out: $("#splao").value } } };
  for (const t of Object.values(body.prices)) for (const k of ["in", "out"]) t[k] = t[k] === "" ? null : +t[k];
  try { S.status = await api("settings", body); await refreshStatus(); fillSettings(); toast("Saved. Cache cleared for the new model"); return true; }
  catch (e) { toast(e.message, 5000); if (!S.adminToken) fillSettings(); return false; }
}
$("#ssave").onclick = saveSettings;
$("#slist").onclick = async () => {
  if (!(await saveSettings())) return; const b = $("#slist"); b.disabled = true;
  try { const d = await api("models"); if (d.error) { $("#testres").innerHTML = `<div class="tr bad"><b>${esc(d.error.message)}</b><br>${esc(d.error.hint || "")}</div>`; }
    else { $("#mlist").innerHTML = d.models.map(m => `<option value="${esc(m)}">`).join(""); $("#testres").innerHTML = d.models.length ? `<div class="tr ok">${d.models.length} models available. Click a model box to choose from the list.</div>` : `<div class="tr">${esc(d.note || "No models listed.")}</div>`; } }
  finally { b.disabled = false; }
};
$("#stest").onclick = async () => {
  if (!(await saveSettings())) return; const b = $("#stest"); b.disabled = true; b.textContent = "Testing…";
  try { const d = await api("test-connection", {}); $("#testres").innerHTML = d.note ? `<div class="tr ok">${esc(d.note)}</div>` : Object.entries(d.tiers).map(([k, v]) => v.ok
      ? `<div class="tr ok"><b>${k}</b> · ${esc(v.model)} works (${v.ms} ms, replied "${esc(v.reply)}")</div>`
      : `<div class="tr bad"><b>${k}</b> · ${esc(v.model)}<br>${esc(v.message)}${v.hint ? `<br><span class="muted">${esc(v.hint)}</span>` : ""}</div>`).join(""); }
  catch (e) { $("#testres").innerHTML = `<div class="tr bad">${esc(e.message)}</div>`; }
  finally { b.disabled = false; b.textContent = "Test connection"; }
};

/* ---------------------------------------------------------------- home animations + live pipeline demo */
const HOME_SCENARIOS = [
  {
    q: "My cab ride in Mumbai was ₹1,450 for Grade B. Covered?",
    steps: [
      { nm: "1. Understand state", dt: "topic=cab · grade=B · city=metro · ₹1,450", cost: "<1 ms · ₹0" },
      { nm: "2. Guarded cache", dt: "Miss · checking (cab, B, metro, ₹1,450, v2)", cost: "1.1 ms · ₹0" },
      { nm: "3. Hybrid Top-3 RRF", dt: "BM25 + local MiniLM-L6-v2 → §3.1, §7.2, §3.2", cost: "Top 3 vs 10" },
      { nm: "4. Rule math + Small tier", dt: "limit ₹900 → eligible ₹900, excess ₹550", cost: "small model" },
      { nm: "5. Number verifier", dt: "Every number verified against rules & §3.1 cited", cost: "0 hallucinations" },
    ],
    ans: "Metro cab limit for Grade B is ₹900/trip (§3.1). Of ₹1,450, ₹900 is eligible and ₹550 is above limit.",
    badges: [["teal", "⚡ small model + rules"], ["amber", "✓ §3.1 verified"], ["", "Live ₹ ledger"]],
  },
  {
    q: "Metro taxi limit for Grade B employee? Fare was ₹1,450.",
    steps: [
      { nm: "1. Understand state", dt: "topic=cab · grade=B · city=metro · ₹1,450", cost: "<1 ms · ₹0" },
      { nm: "2. Guarded cache", dt: "Exact fact key match + cosine ≥ 0.70", cost: "CACHE HIT" },
      { nm: "3. Retrieval & LLM skipped", dt: "0 chunks fetched · 0 LLM calls made", cost: "₹0 LLM spend" },
      { nm: "4. Verified reply served", dt: "Reused verified Grade B metro cab breakdown", cost: "~1.4 ms" },
    ],
    ans: "Instant cache hit in ~1.4 ms with zero model call — facts and policy version match identically.",
    badges: [["teal", "⚡ guarded cache hit"], ["teal", "₹0 LLM cost"], ["", "Exact fact key"]],
  },
  {
    q: "What is the cab limit for Grade A in a metro city?",
    steps: [
      { nm: "1. Understand state", dt: "topic=cab · grade=A · city=metro", cost: "<1 ms · ₹0" },
      { nm: "2. Guarded cache", dt: "High text similarity to Grade B — BLOCKED (A ≠ B)", cost: "GUARDED", warn: true },
      { nm: "3. Hybrid Top-3 RRF", dt: "Retrieves §3.1 for Grade A metro limit", cost: "Top 3" },
      { nm: "4. Rule math + Verifier", dt: "Computes ₹1,200/trip for Grade A · cites §3.1", cost: "Safe reply" },
    ],
    ans: "A naive similarity cache wrongly hands out Grade B's ₹900. PolicyPaisa blocks it and serves Grade A's ₹1,200 (§3.1).",
    badges: [["amber", "🛡️ wrong reuse blocked"], ["teal", "0/16 trap errors"], ["", "Test in Cache Lab"]],
  },
];

let _demoIdx = 0, _demoTimer = null, _demoStepTimer = null, _demoPaused = false;
function renderHomeScenario(idx, animateSteps = true) {
  const sc = HOME_SCENARIOS[idx] || HOME_SCENARIOS[0];
  _demoIdx = idx;
  $$(".dtab").forEach(b => b.classList.toggle("on", +b.dataset.demoIdx === idx));
  const qEl = $("#demo-q"), stEl = $("#demo-steps"), ansEl = $("#demo-answer"), metEl = $("#demo-metrics");
  if (!qEl || !stEl) return;
  qEl.textContent = `“${sc.q}”`;
  stEl.innerHTML = sc.steps.map((s, i) => `<div class="dstep ${s.warn ? "warn" : ""}" data-ds="${i}">
    <span class="dstep-dot"></span>
    <span class="dstep-main"><b>${esc(s.nm)}</b><small>${esc(s.dt)}</small></span>
    <span class="dstep-cost">${esc(s.cost)}</span>
  </div>`).join("");
  ansEl.textContent = sc.ans;
  metEl.innerHTML = sc.badges.map(([c, lbl]) => `<span class="chip ${c}">${esc(lbl)}</span>`).join("")
    + `<button type="button" class="usp-link" style="margin:0 0 0 auto;font-size:12px" id="demo-try">Ask this live →</button>`;
  const tryBtn = $("#demo-try");
  if (tryBtn) tryBtn.onclick = () => { tab("chat"); send(sc.q); };

  clearInterval(_demoStepTimer);
  const rows = $$(".dstep", stEl);
  if (!animateSteps || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    rows.forEach(r => r.classList.add("done"));
    if (rows.length) rows[rows.length - 1].classList.add("active");
    return;
  }
  let cur = 0;
  const tick = () => {
    rows.forEach((r, i) => {
      r.classList.toggle("active", i === cur);
      r.classList.toggle("done", i < cur);
    });
    cur++;
    if (cur >= rows.length) clearInterval(_demoStepTimer);
  };
  tick();
  _demoStepTimer = setInterval(tick, 520);
}

function revealVisibleHome() {
  const els = $$("#v-home [data-reveal]");
  els.forEach(el => {
    const rect = el.getBoundingClientRect();
    if (rect.top < window.innerHeight + 80) el.classList.add("in");
  });
}

function animateCounters() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  $$("#v-home .count-num").forEach(el => {
    const target = Number(el.dataset.count || 0);
    const suffix = el.dataset.suffix || "";
    if (!target) { el.textContent = "0" + suffix; return; }
    const start = performance.now(), dur = 650;
    const step = now => {
      const p = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased) + suffix;
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

/* Keka-style interactive product suite stage */
let _suiteMode = "calc", _suiteCacheTrap = true, _suiteChatStep = 0, _suitePrMerged = false, _suiteCostQ = 20000;
function renderSuiteStage(mode) {
  _suiteMode = mode;
  $$("#suite-nav .suite-tab").forEach(b => b.classList.toggle("on", b.dataset.suite === mode));
  const st = $("#suite-stage");
  if (!st) return;

  if (mode === "calc") {
    const limits = { A: 6000, B: 4000, C: 2500 };
    const grade = st.dataset.grade || "B";
    const amt = +(st.dataset.amt || 5200);
    const lim = limits[grade];
    const elig = Math.min(amt, lim), exc = Math.max(0, amt - lim);
    const pct = Math.min(100, (elig / Math.max(amt, 1)) * 100);
    st.innerHTML = `<div class="suite-pane">
      <div class="row" style="justify-content:space-between">
        <div><h3 style="margin:0">Live Hotel Reimbursement Estimator (Metro §4.1)</h3><small class="muted">Adjust grade and nightly rate — ₹0 AI spend, instant rule math.</small></div>
        <div class="seg" id="sw-grade">${["A", "B", "C"].map(g => `<button type="button" data-g="${g}" aria-pressed="${g === grade}">Grade ${g}</button>`).join("")}</div>
      </div>
      <div style="margin:14px 0 6px">
        <div class="row" style="justify-content:space-between;font-size:13.5px"><span>Hotel spend per night</span><b id="sw-amt-v">${inr(amt)}</b></div>
        <input id="sw-amt" type="range" min="1000" max="8000" step="100" value="${amt}" style="width:100%;margin-top:6px">
      </div>
      <div class="suite-kpis">
        <div class="suite-kpi"><small>Policy v2 Limit</small><b>${inr(lim)}</b></div>
        <div class="suite-kpi"><small>Eligible Payout</small><b style="color:var(--teal)">${inr(elig)}</b></div>
        <div class="suite-kpi"><small>Out of Pocket</small><b style="color:${exc ? "var(--danger)" : "var(--ink)"}">${inr(exc)}</b></div>
      </div>
      <div class="meter"><i class="ok" style="width:${pct}%"></i><i class="over" style="width:${100 - pct}%"></i></div>
      <div class="row" style="justify-content:space-between;margin-top:12px">
        <span class="chip teal">✓ Invoice mandatory (§4.1)</span>
        <button type="button" class="btn primary small" data-suite-go="calc">Open full Claim Calculator →</button>
      </div>
    </div>`;
    $$("#sw-grade button", st).forEach(b => b.onclick = () => { st.dataset.grade = b.dataset.g; renderSuiteStage("calc"); });
    $("#sw-amt", st).oninput = e => { st.dataset.amt = e.target.value; renderSuiteStage("calc"); };
  } else if (mode === "cache") {
    const trap = _suiteCacheTrap;
    st.innerHTML = `<div class="suite-pane">
      <div class="row" style="justify-content:space-between">
        <div><h3 style="margin:0">GuardedCache vs Naive Similarity Cache</h3><small class="muted">Toggle between a look-alike trap and an identical-fact paraphrase.</small></div>
        <div class="seg"><button type="button" data-ctrap="1" aria-pressed="${trap}">Grade A vs B Trap</button><button type="button" data-ctrap="0" aria-pressed="${!trap}">Same Facts Paraphrase</button></div>
      </div>
      <div class="panel" style="margin:12px 0;padding:12px">
        <div style="font-size:13px"><b>Cached:</b> “Cab limit for <b>Grade B</b> in a metro city?”</div>
        <div style="font-size:13px;margin-top:4px"><b>Incoming:</b> ${trap ? "“Cab limit for <b>Grade A</b> in a metro city?”" : "“Metro taxi cap for <b>Grade B</b> employee?”"}</div>
      </div>
      <div class="grid g2">
        <div class="verdict ${trap ? "bad" : "good"}"><h4>Naive Cache (similarity only)</h4>${trap ? "❌ <b>Wrong reuse!</b> Similarity 0.94 ≥ 0.70 — leaks Grade B ₹900 to Grade A." : "✓ Reuses cached answer (similarity 0.89)."}</div>
        <div class="verdict good"><h4>PolicyPaisa GuardedCache</h4>${trap ? "🛡️ <b>Blocked safely!</b> Fact key differs: <code>grade: B ≠ A</code>. Serves ₹1,200 (§3.1)." : "⚡ <b>Instant hit!</b> Fact keys match identically — ₹0 LLM call."}</div>
      </div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" class="btn primary small" data-suite-go="cache">Open interactive Cache Lab →</button></div>
    </div>`;
    $$("[data-ctrap]", st).forEach(b => b.onclick = () => { _suiteCacheTrap = b.dataset.ctrap === "1"; renderSuiteStage("cache"); });
  } else if (mode === "chat") {
    const turns = [
      { q: "What is the cab limit?", topic: "cab", grade: "—", city: "—", amt: "—", note: "Free clarification (₹0): asks for grade & city type with 1-click chips." },
      { q: "Grade B", topic: "cab", grade: "B", city: "—", amt: "—", note: "Slot memory updated locally in <1 ms (₹0 LLM rewrite)." },
      { q: "Mumbai · ₹1,450", topic: "cab", grade: "B", city: "metro", amt: "₹1,450", note: "Rule math: ₹900 eligible, ₹550 excess · Verified §3.1 citation." },
    ];
    const cur = turns[_suiteChatStep];
    st.innerHTML = `<div class="suite-pane">
      <div class="row" style="justify-content:space-between">
        <div><h3 style="margin:0">Multi-Turn Memory Without Rewrite Spend</h3><small class="muted">Click each turn to watch state slots fill at ₹0 LLM cost.</small></div>
        <div class="seg">${turns.map((t, i) => `<button type="button" data-cs="${i}" aria-pressed="${i === _suiteChatStep}">Turn ${i + 1}</button>`).join("")}</div>
      </div>
      <div class="demo-q" style="margin:12px 0">User says: “${esc(cur.q)}”</div>
      <div class="stategrid" style="grid-template-columns:repeat(4,1fr)">
        <div class="statebox"><small>Topic</small><b>${cur.topic}</b></div>
        <div class="statebox ${cur.grade === "—" ? "empty" : ""}"><small>Grade</small><b>${cur.grade}</b></div>
        <div class="statebox ${cur.city === "—" ? "empty" : ""}"><small>City</small><b>${cur.city}</b></div>
        <div class="statebox ${cur.amt === "—" ? "empty" : ""}"><small>Amount</small><b>${cur.amt}</b></div>
      </div>
      <div class="row" style="justify-content:space-between;margin-top:14px">
        <span class="chip teal">${esc(cur.note)}</span>
        <button type="button" class="btn primary small" data-suite-go="chat">Open AI Assistant →</button>
      </div>
    </div>`;
    $$("[data-cs]", st).forEach(b => b.onclick = () => { _suiteChatStep = +b.dataset.cs; renderSuiteStage("chat"); });
  } else if (mode === "hr") {
    st.innerHTML = `<div class="suite-pane">
      <div class="row" style="justify-content:space-between">
        <div><h3 style="margin:0">HR Approvals Queue &amp; Mistake-Reversal PRs</h3><small class="muted">Reverse mistaken approvals/rejections with Git-style Pull Requests &amp; Policy v3 diffs.</small></div>
        <span class="chip ${_suitePrMerged ? "teal" : "amber"}">${_suitePrMerged ? "PR Merged · Audit Logged" : "Open Appeal PR"}</span>
      </div>
      <div class="panel" style="margin:12px 0;padding:12px">
        <div class="row" style="justify-content:space-between"><b>PR-102 · Reverse mistaken rejection on CLM-1003</b><span class="chip">Rohan Kapoor · ₹6,400</span></div>
        <div class="muted" style="font-size:13px;margin-top:6px">Diff: <code>rejected</code> → <code>pending</code> · Reason: Hotel invoice attached after rejection</div>
        <div class="muted" style="font-size:12.5px;margin-top:4px">${_suitePrMerged ? "✓ Claim reverted to pending, audit trail updated, and employee notification queued." : "Waiting for HR reviewer to merge reversal PR or adjust Policy v3 limits."}</div>
      </div>
      <div class="row" style="justify-content:space-between;margin-top:10px">
        <button type="button" class="btn small" id="sw-pr-btn">${_suitePrMerged ? "Reset PR Demo" : "Simulate Merge PR & Notify"}</button>
        <button type="button" class="btn primary small" data-suite-go="hr">Open HR Portal →</button>
      </div>
    </div>`;
    $("#sw-pr-btn", st).onclick = () => { _suitePrMerged = !_suitePrMerged; renderSuiteStage("hr"); };
  } else {
    const q = _suiteCostQ;
    const baseVar = 0.0024 * 85 * q, optVar = 0.00045 * 85 * q;
    const save = Math.max(0, baseVar - optVar);
    st.innerHTML = `<div class="suite-pane">
      <div class="row" style="justify-content:space-between">
        <div><h3 style="margin:0">Monthly AI Cost Projection (Illustrative Scale)</h3><small class="muted">Slide monthly volume to compare Basic 10-chunk RAG vs PolicyPaisa routing + cache.</small></div>
        <span class="chip">${q.toLocaleString("en-IN")} conv / mo</span>
      </div>
      <input id="sw-cq" type="range" min="1000" max="100000" step="1000" value="${q}" style="width:100%;margin:12px 0">
      <div class="bars">
        <div class="bar"><span>Basic RAG</span><div class="track"><div class="fill" style="width:100%;background:var(--muted)"></div></div><span>${inr(Math.round(baseVar))}</span></div>
        <div class="bar"><span>PolicyPaisa</span><div class="track"><div class="fill" style="width:${Math.round(100 * optVar / baseVar)}%;background:var(--teal)"></div></div><span>${inr(Math.round(optVar))}</span></div>
      </div>
      <div class="row" style="justify-content:space-between;margin-top:14px">
        <span class="chip teal">Estimated saving: ~${inr(Math.round(save))} / month (open Cost Analytics for live CSV figures)</span>
        <button type="button" class="btn primary small" data-suite-go="analytics">Open Cost Analytics →</button>
      </div>
    </div>`;
    $("#sw-cq", st).oninput = e => { _suiteCostQ = +e.target.value; renderSuiteStage("cost"); };
  }

  $$("[data-suite-go]", st).forEach(b => b.onclick = () => tab(b.dataset.suiteGo));
}

function initHomeAnimations() {
  const scroller = $(".home-page");
  const prog = $("#home-progress");
  const updateScrollFx = () => {
    revealVisibleHome();
    if (prog && scroller) {
      const max = scroller.scrollHeight - scroller.clientHeight;
      prog.style.transform = `scaleX(${max > 0 ? Math.min(1, scroller.scrollTop / max) : 0})`;
    }
  };

  const reveals = $$("#v-home [data-reveal]");
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(entries => {
      entries.forEach(en => {
        if (en.isIntersecting) {
          en.target.classList.add("in");
          io.unobserve(en.target);
        }
      });
    }, { root: scroller, threshold: 0.01 });
    reveals.forEach(el => io.observe(el));
  } else {
    reveals.forEach(el => el.classList.add("in"));
  }
  if (scroller) scroller.addEventListener("scroll", updateScrollFx, { passive: true });
  updateScrollFx();
  animateCounters();

  // Interactive 3D tilt & floating badge parallax on hero
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const hero = $("#home-hero"), tilt = $("#hero-tilt"), badges = $$(".float-badge");
  if (hero && tilt && !reduced) {
    hero.addEventListener("mousemove", e => {
      const r = hero.getBoundingClientRect();
      const nx = (e.clientX - r.left) / r.width - 0.5;
      const ny = (e.clientY - r.top) / r.height - 0.5;
      tilt.style.transform = `rotateY(${(nx * 6).toFixed(2)}deg) rotateX(${(-ny * 5).toFixed(2)}deg)`;
      badges.forEach(b => {
        const d = +(b.dataset.depth || 12);
        b.style.setProperty("--px", `${(nx * d).toFixed(1)}px`);
        b.style.setProperty("--py", `${(ny * d).toFixed(1)}px`);
      });
    });
    hero.addEventListener("mouseleave", () => {
      tilt.style.transform = "";
      badges.forEach(b => { b.style.setProperty("--px", "0px"); b.style.setProperty("--py", "0px"); });
    });
  }

  // Pointer spotlight on USP cards
  $$("#v-home .usp-card").forEach(card => {
    card.addEventListener("mousemove", e => {
      const r = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${e.clientX - r.left}px`);
      card.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  });

  // Animated moving pulse across the 5-step architecture rail
  const flowSteps = $$("#flow-rail .flow-step");
  let flowIdx = 0, flowPaused = false;
  if (flowSteps.length && !reduced) {
    $("#flow-rail").addEventListener("mouseenter", () => { flowPaused = true; });
    $("#flow-rail").addEventListener("mouseleave", () => { flowPaused = false; });
    flowSteps.forEach((s, i) => s.addEventListener("mouseenter", () => {
      flowSteps.forEach((x, j) => x.classList.toggle("active", j === i));
    }));
    setInterval(() => {
      if (flowPaused || !$("#v-home").classList.contains("on")) return;
      flowIdx = (flowIdx + 1) % flowSteps.length;
      flowSteps.forEach((x, j) => x.classList.toggle("active", j === flowIdx));
    }, 1450);
  }

  // Keka-style product suite module switcher
  $$("#suite-nav .suite-tab").forEach(b => b.onclick = () => renderSuiteStage(b.dataset.suite));
  renderSuiteStage("calc");

  $$(".dtab").forEach(b => b.onclick = () => {
    _demoPaused = true;
    clearInterval(_demoTimer);
    renderHomeScenario(+b.dataset.demoIdx, true);
  });
  renderHomeScenario(0, true);
  clearInterval(_demoTimer);
  if (!reduced) {
    _demoTimer = setInterval(() => {
      if (_demoPaused || !$("#v-home").classList.contains("on")) return;
      renderHomeScenario((_demoIdx + 1) % HOME_SCENARIOS.length, true);
    }, 6200);
  }
}

/* ---------------------------------------------------------------- home actions + boot */
$$("[data-go]").forEach(b => b.onclick = () => { tab(b.dataset.go); if (b.dataset.go === "chat") $("#input").focus(); });
$$("[data-home-q]").forEach(b => b.onclick = () => { tab("chat"); send(b.dataset.homeQ); });

(async () => {
  if (S.empToken) {
    try {
      const a = await api("employee/auth");
      if (!a.authenticated) {
        S.empToken = ""; S.empUser = null;
        try { sessionStorage.removeItem("pp-emp-tok"); sessionStorage.removeItem("pp-emp-user"); } catch {}
      }
    } catch {}
  }
  applyAuthGate();
  renderEmpty(); renderState(null);
  tab("home");
  initHomeAnimations();
  try { await refreshStatus(); } catch (e) { $("#msgs").insertAdjacentHTML("afterbegin", `<div class="banner">Cannot reach the server: ${esc(e.message)}</div>`); }
  window.__pp = { S, send, tab };
})();
})();
