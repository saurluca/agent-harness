/* Agent Harness UI: vanilla JS, no build step.
 * Use-case agnostic: everything rendered comes from /api/usecases (config) and
 * the run's audit-log events. No use-case specific text or logic lives here. */
"use strict";

const $ = (s) => document.querySelector(s);
const STEPS = [
  { label: "Clarify", roles: ["clarifier"], status: ["created", "clarifying"] },
  { label: "Plan", roles: ["planner"], status: ["planning"] },
  { label: "Execute", roles: ["executor"], status: ["executing"] },
  { label: "Check", roles: ["checker"], status: ["checking"] },
  { label: "Result", roles: ["actor"], status: ["done", "escalated"] },
];
const RED = new Set(["tool.blocked", "injection.detected", "run.failed"]);
const AMBER = new Set(["knowledge.conflict"]);
const BLUE = new Set(["decision.requested", "decision.received"]);
const INFO = new Set(["scope.selected", "scope.extended"]);
const EXPERT = new Set(["expert.routed", "knowledge.reused"]);
const isExpertEvent = (e) => EXPERT.has(e.type) || ((e.data || {}).audience === "expert") || (((e.data || {}).request || {}).audience === "expert");

const S = {
  usecases: [], uc: null, runs: [], runId: null, events: [], view: "user",
  es: null, verifyTimer: null, pendingSubmit: {}, inbox: [],
};

/* ---------------------------------------------------------------- helpers */
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "html") n.innerHTML = v; // only used with md() output (escaped)
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) {
    if (c == null || c === false) continue;
    n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return n;
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const user = () => ($("#userInput").value || "demo-user").trim();
const fmtTime = (iso) => { try { return new Date(iso).toLocaleTimeString(); } catch { return iso; } };
const pretty = (o) => typeof o === "string" ? o : JSON.stringify(o, null, 2);
const isEmpty = (o) => o == null || (Array.isArray(o) && !o.length) || (typeof o === "object" && !Object.keys(o).length) || o === "";

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 7000);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body,
  });
  const text = await res.text();
  let data; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    let d = data && data.detail !== undefined ? data.detail : data;
    if (typeof d !== "string") d = JSON.stringify(d);
    throw new Error(`${res.status}: ${d}`);
  }
  return data;
}

/* Minimal safe markdown: escape first, then format. */
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}
function md(src) {
  const lines = esc(src || "").split(/\r?\n/);
  const out = []; let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      const buf = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++; out.push(`<pre><code>${buf.join("\n")}</code></pre>`); continue;
    }
    const h = l.match(/^(#{1,4})\s+(.*)$/);
    if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l)) {
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const isSep = (r) => /^\s*\|?[\s:\-|]+\|?\s*$/.test(r);
      let html = "<table>";
      if (rows.length > 1 && isSep(rows[1])) {
        html += "<thead><tr>" + cells(rows[0]).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead>";
        rows.splice(0, 2);
      }
      html += "<tbody>" + rows.map((r) => "<tr>" + cells(r).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
      out.push(html); continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
      const ordered = /^\s*\d+\./.test(l); const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ""));
      const t = ordered ? "ol" : "ul";
      out.push(`<${t}>` + items.map((x) => `<li>${inline(x)}</li>`).join("") + `</${t}>`); continue;
    }
    if (!l.trim()) { i++; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*\||\s*([-*]|\d+\.)\s+)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    out.push(`<p>${inline(para.join("<br>"))}</p>`);
  }
  return out.join("");
}

function kvList(obj, skip = []) {
  const dl = el("dl", { class: "kv" });
  for (const [k, v] of Object.entries(obj || {})) {
    if (skip.includes(k) || isEmpty(v)) continue;
    dl.append(el("dt", {}, k), el("dd", {}, typeof v === "object" ? pretty(v) : String(v)));
  }
  return dl;
}
const roleChip = (r) => r ? el("span", { class: `role role-${r}` }, r) : null;

/* ---------------------------------------------------------------- header */
async function loadHealth() {
  const b = $("#llmBadge");
  try {
    const h = await api("/api/health");
    const m = h.llm || {};
    b.className = "badge " + (m.mode === "offline" ? "warn" : "info");
    b.textContent = m.mode === "offline" ? "LLM: offline mode" : `LLM: ${m.mode}${m.model ? " · " + m.model : ""}`;
    b.title = m.model || "";
  } catch (e) { b.className = "badge bad"; b.textContent = "API unreachable"; toast(e.message); }
}

async function loadUsecases() {
  try { S.usecases = await api("/api/usecases"); } catch (e) { toast("Use cases: " + e.message); S.usecases = []; }
  const sel = $("#ucSelect"); sel.innerHTML = "";
  if (!S.usecases.length) sel.append(el("option", { value: "" }, "No use cases configured"));
  for (const u of S.usecases) sel.append(el("option", { value: u.id }, `${u.title} — ${u.department}`));
  const saved = localStorage.getItem("harness.uc");
  if (saved && S.usecases.some((u) => u.id === saved)) sel.value = saved;
  selectUsecase(sel.value);
}

function selectUsecase(id) {
  S.uc = S.usecases.find((u) => u.id === id) || null;
  localStorage.setItem("harness.uc", id || "");
  $("#ucDescription").textContent = S.uc ? S.uc.description || "" : "";
  if (!$("#tab-knowledge").classList.contains("hidden")) loadKnowledge();
  const box = $("#examples"); box.innerHTML = "";
  const qs = (S.uc && S.uc.example_questions) || [];
  const chip = (q) => el("button", { type: "button", class: "chip", title: q, onclick: () => { $("#questionInput").value = q; $("#questionInput").focus(); } }, q);
  qs.slice(0, 4).forEach((q) => box.append(chip(q)));
  if (qs.length > 4) {
    const more = el("button", { type: "button", class: "chip more" }, `+${qs.length - 4} more examples`);
    more.addEventListener("click", () => { more.remove(); qs.slice(4).forEach((q) => box.append(chip(q))); });
    box.append(more);
  }
}

function setIntegrity(state, text, title) {
  const b = $("#integrityBadge");
  b.classList.remove("hidden");
  b.className = "badge " + state; b.textContent = text; b.title = title || "";
}
function scheduleVerify(delay = 800) {
  clearTimeout(S.verifyTimer);
  S.verifyTimer = setTimeout(verifyLog, delay);
}
async function verifyLog() {
  if (!S.runId) return;
  try {
    const v = await api(`/api/runs/${encodeURIComponent(S.runId)}/log/verify`);
    if (v.ok) setIntegrity("ok", "Log intact", `${v.count} records, hash chain verified. Last hash ${v.last_hash || ""}`);
    else setIntegrity("bad", "Log tampered", v.message);
  } catch (e) { setIntegrity("neutral", "Log: unknown", e.message); }
}

/* ---------------------------------------------------------------- runs */
async function loadRuns() {
  try { S.runs = await api("/api/runs"); } catch (e) { toast("Runs: " + e.message); return; }
  const ul = $("#runList"); ul.innerHTML = "";
  const runs = [...S.runs].sort((a, b) => String(b.created_at || b.started_at || "").localeCompare(String(a.created_at || a.started_at || "")));
  if (!runs.length) ul.append(el("li", { class: "muted small" }, "No runs yet."));
  for (const r of runs) {
    const uc = S.usecases.find((u) => u.id === (r.usecase || r.usecase_id));
    ul.append(el("li", { class: r.id === S.runId ? "active" : "", onclick: () => openRun(r.id) },
      el("div", { class: "q" }, r.question || r.id),
      el("div", { class: "row between small muted" },
        el("span", {}, uc ? uc.title : (r.usecase || r.usecase_id || "")),
        el("span", { class: "pill " + pillClass(r.status) }, statusLabel(r.status)))));
  }
}
const pillClass = (s) => ["done", "failed", "escalated", "waiting_for_user", "waiting_for_expert"].includes(s) ? s : (s ? "running" : "");
const statusLabel = (s) => s === "waiting_for_user" ? "waiting for you" : s === "waiting_for_expert" ? "waiting for expert" : (s || "–");

async function startRun(ev) {
  ev.preventDefault();
  const question = $("#questionInput").value.trim();
  if (!S.uc) return toast("Pick a use case first.");
  if (!question) return toast("Please enter a question.");
  $("#askBtn").disabled = true;
  try {
    const r = await api("/api/runs", { method: "POST", body: { usecase: S.uc.id, question, user: user() } });
    $("#questionInput").value = "";
    await openRun(r.run_id || r.id);
    loadRuns();
  } catch (e) { toast("Could not start run: " + e.message); }
  finally { $("#askBtn").disabled = false; }
}

async function openRun(id) {
  if (S.es) { S.es.close(); S.es = null; }
  S.runId = id; S.events = []; S.pendingSubmit = {};
  $("#emptyState").classList.add("hidden");
  $("#runContent").classList.remove("hidden");
  $("#exportBtn").disabled = false;
  document.querySelectorAll("#runList li").forEach((li) => li.classList.remove("active"));
  setIntegrity("neutral", "Log: checking…");
  try { S.state = await api(`/api/runs/${encodeURIComponent(id)}`); } catch (e) { S.state = { id }; toast(e.message); }
  const runUc = S.state.usecase || S.state.usecase_id;
  if (runUc && S.usecases.some((u) => u.id === runUc) && (!S.uc || S.uc.id !== runUc)) {
    $("#ucSelect").value = runUc; selectUsecase(runUc);   // keep the picker in sync with the opened run
  }
  render();
  const es = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
  S.es = es;
  es.addEventListener("harness", (m) => {
    if (S.runId !== id) return;
    const ev = JSON.parse(m.data);
    if (S.events.length && ev.seq <= S.events[S.events.length - 1].seq) return; // reconnect replay
    S.events.push(ev);
    renderSoon();
    scheduleVerify();
    if (["run.finished", "run.failed", "result", "decision.requested"].includes(ev.type)) loadRuns();
  });
  es.addEventListener("end", () => { es.close(); refreshState(); scheduleVerify(100); loadRuns(); });
  es.addEventListener("error", (m) => { if (m.data) toast("Event stream: " + m.data); });
  loadRuns();
}
async function refreshState() {
  if (!S.runId) return;
  try { S.state = await api(`/api/runs/${encodeURIComponent(S.runId)}`); renderSoon(); } catch { /* shown elsewhere */ }
}

let _raf = null;
function renderSoon() { if (!_raf) _raf = requestAnimationFrame(() => { _raf = null; render(); }); }

/* ---------------------------------------------------------------- derive */
function derive() {
  const evs = S.events; const st = S.state || {};
  const d = { status: st.status, requests: [], answered: {}, checks: [], result: null, confidence: null, failure: null, alerts: [], stepIdx: 0, maxIdx: 0, scope: null };
  const seenChecks = {};
  for (const e of evs) {
    const data = e.data || {};
    if (e.type === "run.status" && (data.status || data.to)) d.status = data.status || data.to;
    if (e.type === "run.finished") d.status = data.status || (d.status === "escalated" ? "escalated" : "done");
    if (e.type === "run.failed") { d.status = "failed"; d.failure = e; }
    if (e.type === "decision.requested") d.requests.push(data.request || data);
    if (e.type === "scope.selected") d.scope = { ...data, extended: [] };
    if (e.type === "scope.extended" && d.scope) { d.scope.extended.push(...(data.tables || [])); d.scope.tables = data.all_tables || d.scope.tables; }
    if (e.type === "decision.received") {
      const dec = data.decision || data; if (dec.request_id) d.answered[dec.request_id] = dec;
    }
    if (e.type === "check.result") {
      const list = Array.isArray(data.checks) ? data.checks : [data.check || data];
      for (const c of list) if (c && c.name) seenChecks[c.name] = c;
    }
    if (e.type === "confidence") d.confidence = { value: num(data.value ?? data.confidence ?? data.score), explanation: data.explanation || data.detail || data.reason || e.summary, data };
    if (e.type === "result") { d.result = data.result || data; d.outcome = data.outcome; d.interpretation = data.interpretation; }
    if (RED.has(e.type) && e.type !== "run.failed") d.alerts.push(e);
    // stepper
    let idx = null;
    if (e.type === "agent.handoff") idx = stepFor(data.to || data.to_role || e.role, null);
    else if (e.type === "run.status") idx = stepFor(null, data.status || data.to);
    else if (e.type === "result" || e.type === "run.finished") idx = 4;
    else if (e.role && e.type !== "decision.received") idx = stepFor(e.role, null);
    if (idx != null) { d.stepIdx = idx; d.maxIdx = Math.max(d.maxIdx, idx); }
  }
  d.checks = Object.values(seenChecks);
  if (!d.result && st.result) d.result = st.result;
  if (!d.status) d.status = "created";
  d.open = d.requests.filter((r) => !d.answered[r.id]);
  d.expertWait = d.open.filter((r) => r.audience === "expert");
  d.userOpen = d.open.filter((r) => r.audience !== "expert");
  return d;
}
const num = (v) => { const n = Number(v); return Number.isFinite(n) ? n : null; };
function stepFor(role, status) {
  for (let i = 0; i < STEPS.length; i++) {
    if (role && STEPS[i].roles.includes(role)) return i;
    if (status && STEPS[i].status.includes(status)) return i;
  }
  return null;
}

/* ---------------------------------------------------------------- render */
function render() {
  if (!S.runId) return;
  const d = derive(); const st = S.state || {};
  const uc = S.usecases.find((u) => u.id === (st.usecase || st.usecase_id));
  $("#runQuestion").textContent = st.question || (S.events.find((e) => e.type === "run.started")?.data?.question) || S.runId;
  $("#runMeta").textContent = [uc ? `${uc.title} · ${uc.department}` : st.usecase, st.user, S.runId].filter(Boolean).join("  ·  ");
  const waitState = d.userOpen.length ? "waiting_for_user" : d.expertWait.length ? "waiting_for_expert" : d.status;
  const pill = $("#runStatus"); pill.className = "pill " + pillClass(waitState);
  pill.textContent = statusLabel(waitState);
  renderScopeChip(d);
  renderStepper(d); renderBanners(d); renderDecisions(d); renderResult(d); renderTimeline();
}

function renderScopeChip(d) {
  const chip = $("#scopeChip");
  const sc = d.scope || (S.state || {}).scope;
  if (!sc || !sc.title) { chip.classList.add("hidden"); return; }
  const tables = sc.tables || [];
  chip.classList.remove("hidden"); chip.innerHTML = "";
  chip.append(...[el("span", { class: "scope-dot" }), el("span", {}, "Scope: "), el("strong", {}, sc.title),
    el("span", { class: "muted" }, `  ·  ${tables.length} source${tables.length === 1 ? "" : "s"}`),
    (sc.extended || []).length ? el("span", { class: "scope-ext" }, `+${sc.extended.join(", ")} allowed once`) : null].filter(Boolean));
  chip.title = `Hard data scope (enforced by the proxy). Tables: ${tables.join(", ")}` + (sc.selected_by ? ` · selected by ${sc.selected_by}` : "");
}

function renderStepper(d) {
  const ol = $("#stepper"); ol.innerHTML = "";
  const finished = d.status === "done" || (d.result && d.status !== "failed" && !d.open.length);
  STEPS.forEach((s, i) => {
    let cls = "";
    if (finished && d.maxIdx >= 4) cls = "done";
    else if (i < d.stepIdx) cls = "done";
    else if (i === d.stepIdx) cls = d.status === "failed" ? "error" : d.open.length ? "waiting" : "active";
    ol.append(el("li", { class: cls }, s.label));
  });
}

function renderBanners(d) {
  const box = $("#banners"); box.innerHTML = "";
  if (d.failure) {
    const f = d.failure;
    box.append(el("div", { class: "banner bad" }, el("strong", {}, "Run failed: "), f.summary,
      f.data && !isEmpty(f.data) ? el("details", {}, el("summary", {}, "Details"), el("pre", {}, pretty(f.data))) : null));
  }
  if ((S.state || {}).status_note) box.append(el("div", { class: "banner warn" }, el("strong", {}, "Note: "), S.state.status_note));
  if (d.status === "escalated") box.append(el("div", { class: "banner warn" }, el("strong", {}, "Escalated: "), "the agent handed this over to a human. See open points and checks below."));
  if (d.alerts.length) {
    box.append(el("div", { class: "banner bad" }, el("strong", {}, `${d.alerts.length} security event(s): `),
      el("ul", { class: "plain" }, d.alerts.slice(-5).map((a) => el("li", {}, `[${a.type}] ${a.summary}`)))));
  }
  for (const r of d.expertWait) {
    const ex = (r.context || {}).expert || {};
    const mine = r.assignee && r.assignee === user();
    box.append(el("div", { class: "banner expert" }, el("strong", {}, `Waiting for expert ${ex.name || r.assignee} (${ex.domain || "?"}): `),
      `${(r.items || []).length} question(s). `,
      el("span", { class: "muted" }, mine ? "That is you: answer below or in your Inbox." : "The run continues when the expert answers in their inbox.")));
  }
  if (d.userOpen.length) box.append(el("div", { class: "banner info" }, el("strong", {}, "Waiting for you: "), `${d.userOpen.length} decision(s) needed before the agent continues.`));
  else if (!d.expertWait.length && !d.result && !d.failure && !["done", "escalated", "failed"].includes(d.status) && S.events.length) {
    const last = [...S.events].reverse().find((e) => e.audience === "user");
    if (last) box.append(el("div", { class: "banner info" }, el("strong", {}, "Working: "), last.summary));
  }
}

/* --------------------------------------------------------- decision cards */
function renderDecisions(d) {
  const box = $("#decisions");
  // keep typed-in state of open cards: re-render only if the set changed
  const sig = d.requests.map((r) => r.id + (d.answered[r.id] ? ":a" : "")).join("|");
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig; box.innerHTML = "";
  for (const r of d.requests) box.append(decisionCard(r, d.answered[r.id]));
}

function conflictEntries(ctx) {
  const c = ctx.conflict || ctx;
  return c.entries || c.sources || c.options || ctx.entries || [];
}

function decisionCard(r, answered) {
  const ctx = r.context || {};
  const kind = r.kind || "clarify";
  const root = el("div", { class: "card decision" + (answered ? " answered" : "") });
  let card = root;
  if (kind === "expert_review") return expertCard(r, answered);
  card.append(el("div", { class: "kind" }, { clarify: "Clarification needed", conflict: "Conflicting knowledge", review: "Review needed", action: "Approval needed", scope_extension: "Scope extension" }[kind] || kind));
  card.append(el("div", { class: "question" }, r.question));
  if (answered) {
    card.append(el("p", {}, el("strong", {}, "Answered: "), answered.choice,
      answered.user ? el("span", { class: "muted small" }, `  by ${answered.user}`) : null,
      answered.remember ? el("span", { class: "muted small" }, "  · saved as knowledge") : null,
      answered.promote_to ? el("span", { class: "muted small" }, `  · shared with ${answered.promote_to}`) : null,
      answered.comment ? el("span", { class: "muted small" }, `  · "${answered.comment}"`) : null));
    const more = el("details", {}, el("summary", {}, "Show what was asked"));
    card.append(more);
    card = more; // the context goes into the collapsed part
  }

  let ctxSkip = [];
  if (kind === "conflict") {
    const entries = conflictEntries(ctx);
    if (Array.isArray(entries) && entries.length) {
      const c = ctx.conflict || ctx;
      if (c.summary) card.append(el("details", {}, el("summary", {}, "Why this is a conflict"), el("p", { class: "muted small" }, c.summary)));
      card.append(el("div", { class: "side-by-side" }, entries.map((e, i) => typeof e === "object"
        ? el("div", { class: "source-box" },
            el("div", { class: "row between" }, el("strong", {}, e.key || `Source ${i + 1}`), e.status ? el("span", { class: "pill" }, e.status) : null),
            el("div", {}, e.text || pretty(e)),
            el("div", { class: "meta" }, [e.source, e.version != null ? `v${e.version}` : null, e.scope, e.valid_from ? `valid ${e.valid_from}${e.valid_to ? " – " + e.valid_to : ""}` : null].filter(Boolean).join(" · ")))
        : el("div", { class: "source-box" }, String(e)))));
      ctxSkip = ["conflict", "entries", "sources", "summary", "conflict_id", "key"];
    }
  }
  if (kind === "action") {
    const act = ctx.action || ctx.proposed_action || {};
    const draft = ctx.draft || act.draft;
    const args = ctx.args || act.args;
    if (act.action || act.name || ctx.action_name) card.append(el("p", {}, el("strong", {}, "Action: "), act.action || act.name || ctx.action_name));
    if (act.why || ctx.why) card.append(el("p", { class: "muted" }, act.why || ctx.why));
    if (draft) card.append(renderDraft(draft));
    if (args && !isEmpty(args)) card.append(el("div", {}, el("div", { class: "small muted" }, "Arguments"), kvList(args)));
    ctxSkip = ["action", "proposed_action", "draft", "args", "why", "action_name"];
  }
  if (kind === "scope_extension") {
    root.classList.add("scope-card");
    card.append(el("div", { class: "row wrap" }, el("span", { class: "muted small" }, "Outside scope"),
      el("span", { class: "src" }, ctx.scope_title || ctx.scope || "?"), el("span", { class: "muted small" }, "→ needs"),
      (ctx.tables || []).map((t) => el("span", { class: "src strong" }, t))));
    if (Array.isArray(ctx.requests) && ctx.requests.length) card.append(el("details", {}, el("summary", {}, `What the agent tried (${ctx.requests.length})`),
      el("ul", { class: "plain small" }, ctx.requests.map((q) => el("li", {}, `${q.role} · ${q.tool}: `, el("code", {}, String(q.why || "").replace(/^\w+ tried \w+: /, "")))))));
    card.append(el("p", { class: "muted small" }, "“Allow once” opens these tables for this run only. “Deny” keeps the hard scope; the result lists it as an open point."));
    ctxSkip = ["tables", "scope", "scope_title", "requests", "step"];
  }
  if (kind === "clarify" && ctx.scope_choice) {
    card.append(el("div", { class: "scope-list" }, (ctx.scopes || []).map((sc) => el("div", { class: "scope-opt" }, el("strong", {}, sc.title), el("div", { class: "muted small" }, sc.description), el("div", { class: "meta" }, sc.tables)))));
    ctxSkip = ["scope_choice", "scopes"];
  }
  if (kind === "review") {
    if (Array.isArray(ctx.reasons) && ctx.reasons.length) card.append(el("div", {}, el("div", { class: "small muted" }, "Why a review is needed"), el("ul", { class: "plain" }, ctx.reasons.map((x) => el("li", {}, typeof x === "string" ? x : pretty(x))))));
    if (Array.isArray(ctx.checks) && ctx.checks.length) card.append(el("ul", { class: "checks" }, ctx.checks.map((c) => el("li", {},
      el("span", { class: `status-dot st-${c.status}` }, c.status), el("strong", {}, c.name), c.detail ? el("div", { class: "small muted" }, c.detail) : null))));
    if (typeof ctx.answer === "string" && ctx.answer) card.append(el("details", {}, el("summary", {}, "Preview the answer you are reviewing"), el("div", { class: "md", html: md(ctx.answer) })));
    ctxSkip = ["reasons", "checks", "answer"];
  }
  const rest = Object.fromEntries(Object.entries(ctx).filter(([k, v]) => !ctxSkip.includes(k) && !isEmpty(v)));
  if (!isEmpty(rest)) card.append(el("details", {}, el("summary", {}, "Context the agent provided"), kvList(rest)));

  if (answered) return root;

  const remember = el("input", { type: "checkbox" }); remember.checked = !!r.remember_option;
  const share = el("select", {}, el("option", { value: "" }, "only me"), el("option", { value: "department" }, "department"), el("option", { value: "general" }, "everyone"));
  const err = el("div", { class: "error small" });
  const submit = async (choice) => {
    if (!choice || !String(choice).trim()) { err.textContent = "Please choose an option or write an answer."; return; }
    card.querySelectorAll("button, input, select").forEach((b) => (b.disabled = true));
    err.textContent = "";
    try {
      await api(`/api/runs/${encodeURIComponent(r.run_id || S.runId)}/decisions`, { method: "POST", body: {
        request_id: r.id, choice, remember: remember.checked || !!share.value, promote_to: share.value || null, user: user() } });
      card.append(el("p", { class: "muted small" }, "Sent. The agent continues…"));
    } catch (e) {
      err.textContent = "Not accepted: " + e.message;
      card.querySelectorAll("button, input, select").forEach((b) => (b.disabled = false));
    }
  };
  let options = r.options || [];
  if (kind === "action" && !options.length) options = ["Approve", "Reject"];
  const opts = el("div", { class: "options" + (options.some((o) => String(o).length > 50) ? " stacked" : "") });
  options.forEach((o, i) => {
    const neg = /^(reject|deny|no|nein|ablehnen|cancel|abort)\b/i.test(o);
    opts.append(el("button", { type: "button", class: "btn " + (neg ? "danger" : i === 0 && kind !== "conflict" ? "primary" : ""), onclick: () => submit(o) }, o));
  });
  card.append(opts);
  if (r.allow_free_text !== false) {
    const inp = el("input", { type: "text", placeholder: "…or answer in your own words" });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(inp.value); });
    card.append(el("div", { class: "free" }, inp, el("button", { type: "button", class: "btn", onclick: () => submit(inp.value) }, "Send")));
  }
  if (r.remember_option || (kind === "clarify" && !ctx.scope_choice) || kind === "conflict") {
    card.append(el("div", { class: "opts-row" },
      el("label", { class: "row" }, remember, "Save as my knowledge"),
      el("label", { class: "row" }, "Share with:", share)));
  }
  card.append(err);
  return root;
}

/* ------------------------------------------------------------ expert card */
function itemContext(it) {
  const c = it.context || {};
  if (it.kind === "conflict" && Array.isArray(c.entries)) return el("div", { class: "x-ctx" }, c.entries.map((e) => el("div", {}, el("span", { class: "x-opt" }, e.option.split(" ")[0]), ` ${e.text}`, el("span", { class: "meta" }, `  ${e.source}${e.status && e.status !== "approved" ? " · " + e.status : ""}`))));
  if (it.kind === "release") return el("div", { class: "x-ctx" },
    el("div", {}, `Confidence ${Math.round((c.confidence || 0) * 100)}%`, (c.failed_checks || []).length ? ` · checks not passed: ${c.failed_checks.join(", ")}` : ""),
    (c.claims || []).map((cl) => el("div", {}, `${cl.text}: `, el("strong", {}, String(cl.value)), el("span", { class: "meta" }, `  ${(cl.sources || []).join(", ")}`))));
  if (it.kind === "topic") return el("div", { class: "x-ctx" }, `Found in the ${c.where || "request"}: “${c.found_in}”`);
  return null;
}

function expertCard(r, answered) {
  const ctx = r.context || {};
  const ex = ctx.expert || {};
  const items = r.items || [];
  const canAnswer = !answered && (r.assignee ? r.assignee === user() : true);
  const root = el("div", { class: "card decision expert-card" + (answered ? " answered" : "") + (!canAnswer && !answered ? " readonly" : "") });
  root.append(el("div", { class: "row between" },
    el("div", { class: "kind expert-kind" }, r.audience === "expert" ? `Expert review · ${ex.name || r.assignee}` : "Questions from the agent"),
    el("span", { class: "muted small" }, [ctx.domain, ctx.scope ? "scope " + ctx.scope : null].filter(Boolean).join(" · "))));
  root.append(el("div", { class: "question" }, r.question));
  if (ctx.asked_by && r.audience === "expert") root.append(el("p", { class: "muted small x-why" }, `Asked by ${ctx.asked_by}, who is outside the ${ctx.domain} domain. You only get questions the agent cannot settle from data or knowledge; each answer is saved as ${ctx.domain} knowledge and never asked again.`));
  const picks = {}, notes = {};
  const send = el("button", { type: "button", class: "btn primary", disabled: true }, "Send answers");
  const err = el("div", { class: "error small" });
  const refresh = () => { send.disabled = !items.every((it) => picks[it.id]); };
  const rows = el("div", { class: "x-rows" });
  items.forEach((it, n) => {
    const given = answered && answered.answers ? answered.answers[it.id] : null;
    const seg = el("div", { class: "x-seg" });
    (it.options || ["Yes", "No"]).forEach((o) => {
      const short = it.kind === "conflict" ? o.split(" ")[0] : o;
      const b = el("button", { type: "button", class: "x-btn" + (/^no\b/i.test(o) ? " neg" : ""), title: o, disabled: !canAnswer }, short);
      b.addEventListener("click", () => { picks[it.id] = o; seg.querySelectorAll(".x-btn").forEach((x) => x.classList.toggle("on", x === b)); refresh(); });
      seg.append(b);
    });
    const note = el("input", { type: "text", class: "x-note", placeholder: "comment (optional)", disabled: !canAnswer });
    note.addEventListener("input", () => { notes[it.id] = note.value; });
    rows.append(el("div", { class: "x-row" },
      el("div", { class: "x-num" }, String(n + 1)),
      el("div", { class: "x-main" }, el("div", { class: "x-q" }, it.question), itemContext(it),
        given ? el("div", { class: "x-answer" }, "Answer: ", el("strong", {}, given)) : null),
      canAnswer ? el("div", { class: "x-ctl" }, seg, note) : null));
  });
  root.append(rows);
  if (answered) { root.append(el("p", { class: "muted small" }, `Answered by ${answered.user}.`)); return root; }
  if (!canAnswer) { root.append(el("p", { class: "muted small" }, `Only ${ex.name || r.assignee} can answer. Switch the user id to ${r.assignee} to answer as the expert.`)); return root; }
  send.addEventListener("click", async () => {
    const answers = {};
    for (const it of items) answers[it.id] = picks[it.id] + (notes[it.id] && notes[it.id].trim() ? ` – ${notes[it.id].trim()}` : "");
    send.disabled = true; err.textContent = "";
    try {
      await api(`/api/runs/${encodeURIComponent(r.run_id || S.runId)}/decisions`, { method: "POST", body: { request_id: r.id, choice: "Send answers", user: user(), answers } });
      root.querySelectorAll("button, input").forEach((b) => (b.disabled = true));
      root.append(el("p", { class: "muted small" }, "Sent. Saved as domain knowledge; the agent continues."));
      setTimeout(loadInbox, 400);
    } catch (e) { err.textContent = "Not accepted: " + e.message; send.disabled = false; }
  });
  root.append(el("div", { class: "x-foot" }, el("span", { class: "muted small" }, `${items.length} question(s) · one answer each`), send), err);
  return root;
}

/* ---------------------------------------------------------------- inbox */
async function loadInbox() {
  let list;
  try { list = await api(`/api/inbox?user=${encodeURIComponent(user())}`); } catch { return; }
  S.inbox = list || [];
  const b = $("#inboxBadge");
  b.textContent = String(S.inbox.length); b.classList.toggle("hidden", !S.inbox.length);
  const box = $("#inboxList");
  const sig = S.inbox.map((r) => r.id).join("|") + "@" + user();
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig; box.innerHTML = "";
  if (!S.inbox.length) { box.append(el("p", { class: "muted small" }, `Nothing waiting for ${user()}.`)); return; }
  for (const r of S.inbox) {
    box.append(el("div", { class: "inbox-meta" },
      el("span", {}, r.usecase_title || r.usecase), el("span", { class: "muted" }, " · "),
      el("a", { href: `#run=${r.run_id}`, onclick: () => openRun(r.run_id) }, "open run")));
    box.append(decisionCard(r, null));
  }
}

/* ---------------------------------------------------------------- result */
function renderDraft(dr) {
  if (typeof dr !== "object") return el("div", { class: "draft" }, el("div", { class: "body" }, String(dr)));
  const body = dr.body || dr.text || dr.content;
  const title = dr.subject || dr.title || dr.id || "Draft";
  return el("div", { class: "draft" }, el("strong", {}, title), kvList(dr, ["body", "text", "content", "subject", "title"]),
    body ? el("div", { class: "body" }, typeof body === "string" ? body : pretty(body)) : null);
}

function confColor(v) { return v >= 0.75 ? "var(--ok)" : v >= 0.5 ? "var(--warn)" : "var(--bad)"; }

function renderResult(d) {
  const box = $("#resultArea"); box.innerHTML = "";
  const r = d.result;
  if (!r && !d.checks.length && !d.confidence) return;
  const card = el("div", { class: "card result" });
  if (r) {
    card.append(el("div", { class: "row between" }, el("h2", {}, "Result"),
      d.outcome ? el("span", { class: "pill " + (d.outcome === "rejected" ? "failed" : d.outcome === "accepted" ? "done" : "escalated") }, String(d.outcome).replace(/_/g, " ")) : null));
    if (d.interpretation && typeof d.interpretation === "string") card.append(el("p", { class: "muted small" }, "Understood as: " + d.interpretation));
    card.append(el("div", { class: "md", html: md(r.answer || "") }));
  }
  if (d.confidence && d.confidence.value != null) {
    const v = d.confidence.value > 1 ? d.confidence.value / 100 : d.confidence.value;
    card.append(el("h2", { class: "section-title" }, "Confidence"));
    card.append(el("div", { class: "confidence" },
      el("span", { class: "conf-value", style: `color:${confColor(v)}` }, `${Math.round(v * 100)}%`),
      el("div", { class: "meter" }, el("div", { style: `width:${Math.round(v * 100)}%;background:${confColor(v)}` }))));
    if (d.confidence.explanation) card.append(el("p", { class: "muted small" }, d.confidence.explanation));
  }
  if (d.checks.length) {
    card.append(el("h2", { class: "section-title" }, "Checks"));
    card.append(el("ul", { class: "checks" }, d.checks.map((c) => el("li", {},
      el("span", { class: `status-dot st-${c.status}` }, c.status), el("strong", {}, c.name),
      (c.rule_ids || []).map((id) => el("span", { class: "rule" }, id)),
      c.detail ? el("div", { class: "small muted" }, c.detail) : null,
      !isEmpty(c.evidence) ? el("details", {}, el("summary", {}, `Evidence (${c.evidence.length})`), el("pre", {}, pretty(c.evidence))) : null))));
  }
  if (r) {
    const list = (title, items) => items && items.length ? [el("h2", { class: "section-title" }, title), el("ul", { class: "plain" }, items.map((x) => el("li", {}, typeof x === "string" ? x : pretty(x))))] : [];
    card.append(...list("Assumptions", r.assumptions));
    card.append(...list("Open points", r.open_points));
    if (r.drafts && r.drafts.length) { card.append(el("h2", { class: "section-title" }, "Drafts")); r.drafts.forEach((dr) => card.append(renderDraft(dr))); }
    if (r.proposed_actions && r.proposed_actions.length) {
      card.append(el("h2", { class: "section-title" }, "Proposed actions (need approval)"));
      card.append(el("ul", { class: "plain" }, r.proposed_actions.map((a) => el("li", {}, el("strong", {}, a.action || a.name || "action"), a.why ? ` — ${a.why}` : "",
        a.args && !isEmpty(a.args) ? el("details", {}, el("summary", {}, "Arguments"), el("pre", {}, pretty(a.args))) : null))));
    }
    if (r.claims && r.claims.length) {
      card.append(el("h2", { class: "section-title" }, "Sources per claim"));
      card.append(el("div", {}, r.claims.map((c) => el("div", { class: "claim" },
        el("div", {}, c.text, c.value != null && c.value !== "" ? el("strong", {}, `  = ${typeof c.value === "object" ? pretty(c.value) : c.value}`) : null),
        el("div", {}, (c.sources || []).length ? c.sources.map((s) => el("span", { class: "src" }, s)) : el("span", { class: "small", style: "color:var(--bad)" }, "no source")),
        c.query ? el("details", {}, el("summary", {}, "Show query"), el("pre", {}, c.query)) : null))));
    }
  }
  box.append(card);
}

/* ---------------------------------------------------------------- timeline */
function evClass(e) {
  if (RED.has(e.type)) return (e.data || {}).out_of_scope ? "ev-scope-block" : "ev-bad";
  if (INFO.has(e.type)) return "ev-info";
  if (isExpertEvent(e)) return "ev-expert";
  if (AMBER.has(e.type)) return "ev-warn";
  if (BLUE.has(e.type)) return "ev-decision";
  if (e.type === "check.result") {
    const s = (e.data || {}).status; return s === "fail" ? "ev-bad" : s === "warn" ? "ev-warn" : s === "pass" ? "ev-ok" : "";
  }
  if (e.type === "result" || e.type === "run.finished" || e.type === "action.executed") return "ev-ok";
  return e.audience === "tech" ? "ev-tech" : "";
}
function renderTimeline() {
  const ol = $("#timeline");
  const atBottom = ol.parentElement.scrollHeight - ol.parentElement.scrollTop - ol.parentElement.clientHeight < 40;
  ol.innerHTML = "";
  const tech = S.view === "tech";
  const evs = S.events.filter((e) => tech || e.audience !== "tech");
  if (!evs.length) ol.append(el("li", { class: "muted small" }, S.runId ? "Waiting for events…" : "Start or open a run."));
  for (const e of evs) {
    const data = e.data || {};
    const head = el("div", { class: "ev-head" },
      tech ? el("span", {}, `#${e.seq}`) : null,
      el("span", {}, fmtTime(e.at)), el("span", { class: "ev-type" }, e.type));
    if (e.type === "agent.handoff") {
      const from = data.from || data.from_role;
      if (from) head.append(roleChip(from), el("span", { class: "arrow" }, "→"));
      const to = data.to || data.to_role || e.role;
      if (to) head.append(roleChip(to));
    } else if (e.role) head.append(roleChip(e.role));
    const li = el("li", { class: evClass(e) }, head, el("div", { class: "ev-summary", title: e.summary }, e.summary));
    if (tech) {
      if (!isEmpty(data)) li.append(el("details", {}, el("summary", {}, "Data"), el("pre", {}, pretty(data))));
      li.append(el("div", { class: "hash", title: "prev_hash → hash" }, `${(e.prev_hash || "").slice(0, 12)}… → ${(e.hash || "").slice(0, 12)}…`));
    } else if (e.type === "tool.blocked" || e.type === "injection.detected" || e.type === "knowledge.conflict" || e.type === "expert.routed") {
      if (!isEmpty(data)) li.append(el("details", {}, el("summary", {}, "Why"), el("pre", {}, pretty(data))));
    }
    ol.append(li);
  }
  if (atBottom) ol.parentElement.scrollTop = ol.parentElement.scrollHeight;
}

/* ---------------------------------------------------------------- knowledge */
async function loadKnowledge() {
  const box = $("#knowledgeList"); box.innerHTML = "";
  let entries;
  try { entries = await api(`/api/knowledge?user=${encodeURIComponent(user())}${S.uc ? "&usecase=" + encodeURIComponent(S.uc.id) : ""}`); }
  catch (e) { box.append(el("p", { class: "error small", style: "color:var(--bad)" }, "Could not load knowledge: " + e.message)); return; }
  const groups = [["user", "My knowledge"], ["department", "Department"], ["general", "Everyone (general)"]];
  for (const [scope, title] of groups) {
    const list = entries.filter((e) => e.scope === scope);
    const g = el("div", { class: "kgroup" }, el("h2", {}, `${title} (${list.length})`));
    if (!list.length) g.append(el("p", { class: "muted small" }, "No entries."));
    for (const e of list) g.append(knowledgeEntry(e));
    box.append(g);
  }
}
function knowledgeEntry(e) {
  const meta = [`v${e.version}`, e.status, e.owner, e.source, e.valid_from ? `valid ${e.valid_from}${e.valid_to ? " – " + e.valid_to : ""}` : null, e.created_by && e.created_by !== "system" ? `by ${e.created_by}` : null].filter(Boolean).join(" · ");
  const node = el("div", { class: "kentry" }, el("div", { class: "key" }, e.key), el("div", { class: "text" }, e.text), el("div", { class: "meta" }, meta));
  if (e.reason) node.append(el("div", { class: "meta" }, "Reason: " + e.reason));
  const hist = (e.history || []).filter((h) => h.id !== e.id);
  if (hist.length) node.append(el("details", {}, el("summary", {}, `History of this concept (${hist.length + 1} versions)`),
    el("ul", { class: "plain small" }, (e.history || []).map((h) => el("li", {}, `v${h.version} · ${h.scope} · ${h.status} · ${h.created_by || ""} · ${fmtTime(h.created_at)}: ${h.text}`)))));
  if (e.scope !== "general") {
    const sel = el("select", {}, e.scope === "user" ? el("option", { value: "department" }, "to department") : null, el("option", { value: "general" }, "to everyone"));
    const btn = el("button", { class: "btn small", onclick: async () => {
      btn.disabled = true;
      try { await api(`/api/knowledge/${encodeURIComponent(e.id)}/promote`, { method: "POST", body: { to: sel.value, by: user() } }); loadKnowledge(); }
      catch (err) { toast("Promote failed: " + err.message); btn.disabled = false; }
    } }, "Promote");
    node.append(el("div", { class: "actions" }, btn, sel));
  }
  return node;
}

/* ---------------------------------------------------------------- wiring */
function init() {
  $("#ucSelect").addEventListener("change", (e) => selectUsecase(e.target.value));
  $("#askForm").addEventListener("submit", startRun);
  $("#questionInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) startRun(e); });
  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
    if (e.key === "/" && !typing) { e.preventDefault(); $("#questionInput").focus(); }
    if (e.key === "Escape" && typing) document.activeElement.blur();
  });
  $("#refreshRuns").addEventListener("click", loadRuns);
  $("#refreshKnowledge").addEventListener("click", loadKnowledge);
  $("#refreshInbox").addEventListener("click", () => { $("#inboxList").dataset.sig = ""; loadInbox(); });
  $("#exportBtn").addEventListener("click", () => { if (S.runId) window.location.href = `/api/runs/${encodeURIComponent(S.runId)}/export`; });
  $("#userInput").value = localStorage.getItem("harness.user") || "demo-user";
  $("#userInput").addEventListener("change", () => { localStorage.setItem("harness.user", user()); loadKnowledge(); loadInbox(); $("#decisions").dataset.sig = ""; renderSoon(); });
  document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    S.view = b.dataset.view; renderTimeline();
  }));
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    document.querySelectorAll(".tabpanel").forEach((p) => p.classList.toggle("hidden", p.id !== "tab-" + t.dataset.tab));
    if (t.dataset.tab === "knowledge") loadKnowledge();
    if (t.dataset.tab === "inbox") { $("#inboxList").dataset.sig = ""; loadInbox(); }
  }));
  loadHealth();
  loadUsecases().then(() => {
    loadRuns();
    const m = location.hash.match(/run=([\w.-]+)/); if (m) openRun(m[1]);
  });
  setInterval(loadRuns, 8000);
  loadInbox(); setInterval(loadInbox, 4000);
  const tabParam = location.hash.match(/tab=(\w+)/); if (tabParam) document.querySelector(`.tab[data-tab="${tabParam[1]}"]`)?.click();
  window.addEventListener("hashchange", () => { const m = location.hash.match(/run=([\w.-]+)/); if (m && m[1] !== S.runId) openRun(m[1]); });
}
init();
