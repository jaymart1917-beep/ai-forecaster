/* Plain JavaScript, no libraries. All text that comes from Python goes through esc() before it is shown. */
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = p => p == null ? "–" : p > 0 && p < .01 ? "<1%" : p < 1 && p > .99 ? ">99%" : Math.round(p * 100) + "%";
const day = t => t ? new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
const when = t => t ? new Date(t).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const RESULT = { YES: "Yes", NO: "No", CANCELED: "Canceled", SPLIT: "Split result", CONDITION_NOT_MET: "Condition not met", OPINION: "Opinion, not scored" };
const page = $("#page");
let turn = 0, tab = "open", search = "", draft = null, watching = false;

async function call(name, ...args) {
  let r;
  try { r = await window.pywebview.api[name](...args); } catch { throw new Error("The app lost contact with its engine. Close it and open it again."); }
  if (!r || !r.ok) throw new Error(r?.error || "Something went wrong.");
  return r.data;
}
let toastTimer;
function toast(text, error = false) {
  const t = $("#toast"); t.textContent = text; t.className = "toast" + (error ? " error" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.hidden = true, error ? 9000 : 4500);
}
async function busy(btn, text, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${esc(text)}`;
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { if (btn.isConnected) { btn.disabled = false; btn.innerHTML = old; } }
}
async function go(name, ...args) {
  const mine = ++turn;
  $$(".nav").forEach(b => b.dataset.page === (name === "detail" ? "forecasts" : name) ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  try {
    const draw = await PAGES[name](...args);
    if (mine !== turn) return;
    page.innerHTML = draw.html; page.style.animation = "none"; void page.offsetWidth; page.style.animation = "";
    $("#main").scrollTop = 0; draw.ready?.();
  } catch (e) { if (mine === turn) page.innerHTML = `<h1>This page could not be opened</h1><p class="lead">${esc(e.message)}</p>`; }
}

/* --- shared pieces --- */
function resultTag(c) {
  if (!c.result) return c.own ? `<span class="tag blue">Your question</span>` : `<span class="tag">${esc(c.category)}</span>`;
  const tone = c.result === "YES" ? "good" : c.result === "NO" ? "bad" : "warn";
  return `<span class="tag ${tone}">${c.result === "YES" || c.result === "NO" ? "Result: " : ""}${esc(RESULT[c.result])}</span>` + (c.own ? `<span class="tag blue">Your question</span>` : "");
}
const row = c => `<button class="q" data-open="${esc(c.source)}|${esc(c.id)}"><div><b>${esc(c.title)}</b><br><small>${resultTag(c)}${c.result ? "" : c.opinion ? "" : "closes " + day(c.closes_at)}</small></div>
  <div class="nums"><div><small>AI</small><strong>${pct(c.probability)}</strong></div>${c.own ? (c.own_prediction != null ? `<div><small>You</small><strong>${pct(c.own_prediction)}</strong></div>` : "") : `<div><small>Market</small><strong>${pct(c.market)}</strong></div>`}</div></button>`;
const list = (cs, none) => cs.length ? `<div class="list">${cs.map(row).join("")}</div>` : `<div class="card muted">${none}</div>`;
page.addEventListener("click", e => {
  const open = e.target.closest("[data-open]"), link = e.target.closest("[data-link]"), to = e.target.closest("[data-go]");
  if (open) go("detail", ...open.dataset.open.split("|"));
  else if (link) call("open_link", link.dataset.link).catch(x => toast(x.message, true));
  else if (to) go(to.dataset.go);
});
function dueCards(items) {
  return items.map(d => `<div class="card note" data-due="${esc(d.id)}"><h3>What happened? ${esc(d.title)}</h3>
    <p class="sm">${d.found && d.found.answer !== "UNCLEAR" ? `The AI thinks the answer is <b>${esc(RESULT[d.found.answer])}</b>. ${esc(d.found.source)}: “${esc(d.found.quote)}” <button class="link" data-link="${esc(d.found.url)}">Open source</button>`
      : d.found ? "The AI looked in the news but found no clear answer." : "The deadline has passed. The AI has not looked for the result yet."}</p>
    <div class="row end">${resultButtons(d.condition)}${d.found && d.found.answer !== "UNCLEAR" ? "" : `<button class="btn" data-look>Look it up</button>`}</div></div>`).join("");
}
const resultButtons = cond => [["YES", "Yes"], ["NO", "No"], ...(cond ? [["CONDITION_NOT_MET", "Condition not met"]] : []), ["CANCELED", "Can't be decided"]].map(([k, t]) => `<button class="btn" data-result="${k}">${t}</button>`).join("");
/* Two clicks, as an answer goes into the permanent record. */
function wireResults(root, id, after) {
  $$("[data-result]", root).forEach(b => b.onclick = () => {
    if (!b.dataset.sure) { $$("[data-sure]", root).forEach(x => { x.textContent = x.dataset.sure; delete x.dataset.sure; }); b.dataset.sure = b.textContent; b.textContent = `Confirm: ${b.dataset.sure}`; return; }
    busy(b, "Saving", async () => { await call("confirm", id, b.dataset.result); toast("Saved in the permanent record."); refreshDue(); checkRecords(); after(); });
  });
}
async function refreshDue() {
  const h = await call("home"); $("#nav-due").hidden = !h.due.length; $("#nav-due").textContent = h.due.length; return h;
}

/* --- charts --- */
function calibration(points) {
  const x = v => 48 + v * 420, y = v => 372 - v * 340;
  const ticks = [0, .25, .5, .75, 1];
  return `<svg class="chart" viewBox="0 0 500 420" role="img" aria-label="Calibration chart. The table below has the same numbers.">
    ${ticks.map(t => `<line class="grid" x1="48" x2="468" y1="${y(t)}" y2="${y(t)}"/><text x="40" y="${y(t) + 4}" text-anchor="end">${t * 100}%</text><text x="${x(t)}" y="392" text-anchor="middle">${t * 100}%</text>`).join("")}
    <line class="ideal" x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}"/><text x="${x(.7)}" y="${y(.8)}" text-anchor="end">perfect</text>
    <text x="258" y="414" text-anchor="middle">What the AI said</text><text x="48" y="18">How often it happened</text>
    ${points.map(p => `<circle class="pt" cx="${x(p.said)}" cy="${y(p.happened)}" r="${Math.min(16, 6 + Math.sqrt(p.n) * 1.5)}" data-tip="Said ${pct(p.said)} on average, happened ${pct(p.happened)} of the time (${plural(p.n, "question")})"/>`).join("")}</svg>`;
}
document.addEventListener("mousemove", e => {
  const t = e.target.closest?.("[data-tip]"), tip = $("#tip"); tip.hidden = !t;
  if (t) { tip.textContent = t.dataset.tip; tip.style.left = Math.min(e.clientX + 14, innerWidth - 330) + "px"; tip.style.top = e.clientY + 14 + "px"; }
});
/* `top` is shared by every group on a card, so bar lengths can be compared. */
function verdict(m) {
  const lead = { ai: "The AI is ahead of the market", market: "The market is ahead of the AI", tie: "The AI and the market are level" }[m.leader];
  if (!m.n) return `<b>No winner yet</b><p class="muted">This fills in once questions are decided. Whoever has the lower score wins.</p>`;
  return `<b>${lead}${m.enough ? "" : " so far, but it is too early to judge"}</b><p class="muted">AI ${m.ai.toFixed(3)}, market ${m.market.toFixed(3)}. Lower is better. The AI was closer on ${m.ai_closer} of ${plural(m.n, "question")}, the market on ${m.market_closer}.${m.enough ? "" : " At least 50 are needed."}</p>`;
}
function bars(items, top) {
  return items.filter(i => i.v != null).map(i => `<div class="bar ${i.ai ? "ai" : ""}" data-tip="${esc(i.name)}: ${i.v.toFixed(3)}. Lower is better."><span>${esc(i.name)}</span><span><i style="width:${Math.max(.5, i.v / top * 100)}%"></i></span><b>${i.v.toFixed(3)}</b></div>`).join("");
}

/* --- pages --- */
const DAY = { done: ["good", "Done"], waiting: ["warn", "Waiting"], running: ["blue", "Running now"], skipped: ["bad", "Skipped"], failed: ["bad", "Failed"], stopped: ["bad", "Stopped"], missed: ["warn", "Missed"] };
const dayTag = s => `<span class="tag ${DAY[s]?.[0] || ""}">${DAY[s]?.[1] || esc(s)}</span>`;
const PAGES = {
  async home() {
    const h = await refreshDue(), s = h.score, ai = s.versions[s.main];
    return { html: `<h1>Can a small, free AI predict the news?</h1><p class="lead">Every day it researches 5 real questions and locks its answers before the outcome is known. They can't be edited afterwards.</p>
      ${dueCards(h.due)}${h.due.length ? "<br>" : ""}
      <div class="tiles"><div class="card"><small>Waiting for a result</small><div class="num">${h.open}</div></div>
      <div class="card"><small>Decided so far</small><div class="num">${h.resolved}</div></div>
      <div class="card"><small>AI score (0 is perfect)</small><div class="num">${ai ? ai.brier.toFixed(3) : "–"}</div>${ai ? "<small>Always saying 50% scores 0.250</small>" : ""}</div></div>
      <div class="card" style="margin-top:12px"><b>${esc(s.label)}</b> <span class="muted">${s.n} of ${s.enough} scored questions. ${s.n < s.enough ? "With fewer, luck matters more than skill." : ""}</span><div class="meter"><i style="width:${Math.min(100, s.n / s.enough * 100)}%"></i></div></div>
      <h2>Is the AI beating the market?</h2><div class="card">${verdict(s.against_market)}</div>
      <h2>Daily run</h2><div class="card">${h.day ? `${dayTag(h.day.status)} <b>${day(h.day.day + "T12:00")}</b><p class="muted sm" style="margin-top:6px">${esc(h.day.note)}</p>` : "No daily run yet."}<p class="muted sm">Due every day at ${h.hour % 12 || 12}:00 ${h.hour < 12 ? "AM" : "PM"}, or as soon as the PC is on.</p></div>
      <h2>Next results</h2>${list(h.next, "Nothing is waiting for a result.")}
      <h2>Latest forecasts</h2>${list(h.latest, "No forecasts yet. The first daily run will add some.")}`,
      ready() { wireDue(() => go("home")); } };
  },
  async forecasts() {
    const all = await call("forecasts");
    const show = () => {
      const f = all.filter(c => (tab === "own" ? c.own : tab === "done" ? c.result && !c.own : !c.result && !c.own) && c.title.toLowerCase().includes(search.toLowerCase()));
      $("#list").innerHTML = list(f, search ? "Nothing matches your search." : { open: "Nothing is waiting for a result.", done: "No results yet.", own: "You haven't asked a question yet." }[tab]);
      $$("[data-tab]").forEach(b => b.setAttribute("aria-pressed", b.dataset.tab === tab));
    };
    const n = { open: all.filter(c => !c.result && !c.own).length, done: all.filter(c => c.result && !c.own).length, own: all.filter(c => c.own).length };
    return { html: `<h1>Forecasts</h1><p class="lead">Click one to see the reasoning and sources. The AI never sees the market's number. It is only here to compare.</p>
      <div class="row" style="margin-bottom:16px">${[["open", "Open"], ["done", "Decided"], ["own", "Your questions"]].map(([k, t]) => `<button class="btn" data-tab="${k}">${t} (${n[k]})</button>`).join("")}<input type="search" id="search" placeholder="Search" aria-label="Search" style="flex:1;min-width:160px" value="${esc(search)}"></div><div id="list"></div>`,
      ready() { show(); $$("[data-tab]").forEach(b => b.onclick = () => { tab = b.dataset.tab; show(); }); $("#search").oninput = e => { search = e.target.value; show(); }; } };
  },
  async detail(source, id) {
    const d = await call("detail", source, id);
    if (!d) throw new Error("That forecast was not found.");
    const x = d.detail.find(y => y.main) || d.detail[0];
    const marks = [d.own ? ["You", d.own_prediction] : ["Market", d.market]].filter(m => m[1] != null);
    const body = () => { const r = x.reasoning, part = (t, s) => s ? `<div class="card"><h3>${t}</h3><p>${esc(s)}</p></div>` : "";
      return `${r ? `<p class="muted sm" style="margin:12px 0">The AI answered ${plural(x.runs.length, "time")} and the middle answer counts. This is the reasoning closest to it.</p>${part("Situation now", r.status_quo)}<div class="two" style="margin:12px 0">${part("Why it might happen", r.case_yes)}${part("Why it might not", r.case_no)}</div>${part("How often this happens (the AI's own estimate)", r.base_rate)}${part("What moved it away from the starting point", r.adjustment)}` : `<div class="card note" style="margin:12px 0">No forecast: ${esc(x.note)}</div>`}
        ${x.past_data ? part("Past data (calculated, not written by the AI)", x.past_data) : ""}
        <details><summary>All ${plural(x.runs.length, "answer")}</summary><div class="card">${x.runs.map(s => `<div class="sm">${s.n}. ${s.error ? `<span class="tag warn">Rejected</span>${esc(s.error.replace(/^\w+Error: /, ""))}` : `<b>${pct(s.probability)}</b>`}</div>`).join("") || "None"}</div></details>
        <h2>Sources${x.evidence ? ` <span class="tag ${x.evidence.startsWith("Weak") ? "warn" : ""}">${esc(x.evidence)}</span>` : ""}</h2><div class="card">${x.sources.map((s, i) => `<div class="src"><button class="link" data-link="${esc(s.url)}">[${i + 1}] ${esc(s.title)}</button><br><small>${esc(s.source)}, ${day(s.published_at)}</small></div>`).join("") || "No articles were found."}</div>
        <details><summary>Proof that this was not changed</summary><div class="card sm">Record ${x.seq}, locked ${when(d.locked_at)}<div class="mono">${esc(x.hash)}</div></div></details>`; };
    return { html: `<button class="link" data-go="forecasts">‹ All forecasts</button><h1 style="margin-top:10px">${esc(d.title)}</h1>
      <p class="lead">${resultTag(d)} locked ${when(d.locked_at)}${d.opinion ? "" : `, closes ${day(d.closes_at)}`}</p>
      <div class="card"><div class="row" style="gap:16px;align-items:flex-end"><span class="big">${pct(d.probability)}</span><span class="muted">${d.probability == null ? "The AI made no forecast" : "chance of yes, says the AI"}</span></div>
        ${d.probability == null ? "" : `<div class="gauge"><i style="width:${d.probability * 100}%"></i>${marks.map(([n, p]) => `<span style="left:${p * 100}%"></span><em style="left:${Math.min(93, Math.max(7, p * 100))}%">${n} ${pct(p)}</em>`).join("")}</div>`}
        ${d.brier != null ? `<p>The answer was <b>${RESULT[d.result]}</b>. Score for this one: <b>${d.brier.toFixed(3)}</b> <span class="muted">(0 is perfect, 1 is certain and wrong)</span></p>${d.market_brier == null ? "" : `<p>${d.brier < d.market_brier ? "The <b>AI</b> was closer than the market" : d.brier > d.market_brier ? "The <b>market</b> was closer than the AI" : "The AI and the market were equally close"}. <span class="muted">Market score: ${d.market_brier.toFixed(3)}</span></p>`}` : d.why_unscored ? `<p class="muted">Not scored: ${esc(d.why_unscored)}.</p>` : ""}</div>
      ${d.own && !d.opinion ? `<details id="own-result"><summary>${d.result ? "Correct the result" : "Already decided? Enter the result"}</summary><div class="card row">${resultButtons(d.asked.condition)}</div></details>` : ""}
      <h2>Reasoning</h2><div id="body"></div>
      <details><summary>Exact rules</summary><div class="card"><p class="sm">${esc(d.rules)}</p>${d.url ? `<br><button class="link" data-link="${esc(d.url)}">Open the question's page</button>` : ""}</div></details>`,
      ready() { $("#body").innerHTML = body();
        const o = $("#own-result"); if (o) wireResults(o, d.id, () => go("detail", source, id)); } };
  },
  async scores() {
    const s = await call("scores");
    const block = (x, own) => { const m = x.versions[x.main];
      if (!m) return `<div class="card"><b>${esc(x.label)}</b><p class="muted">0 scored questions${own ? "" : ". Results appear here after the first questions are decided"}.</p></div>`;
      const top = Math.max(.5, m.brier, m.always_50, m.always_no, m.brier_where_priced ?? 0, m.market ?? 0, own ? x.own.you ?? 0 : 0, own ? x.own.ai ?? 0 : 0);
      return `<div class="card"><b>${esc(m.label)}</b> <span class="muted">Based on ${plural(m.n, "scored question")}.</span>
        ${bars([{ name: "AI", v: m.brier, ai: 1 }, { name: "Always saying 50%", v: m.always_50 }, { name: "Always saying no", v: m.always_no }], top)}
        ${!own && m.market_n ? `<p class="muted sm" style="margin-top:14px">Against the market, on the ${plural(m.market_n, "question")} with a price:</p>${bars([{ name: "AI", v: m.brier_where_priced, ai: 1 }, { name: "Market", v: m.market }], top)}` : ""}
        ${own && x.own.n ? `<p class="muted sm" style="margin-top:14px">You against the AI, on the ${plural(x.own.n, "question")} you both predicted. ${esc(x.own.label)}.</p>${bars([{ name: "AI", v: x.own.ai, ai: 1 }, { name: "You", v: x.own.you }], top)}` : ""}</div>`; };
    const a = s.auto, not = x => x.not_scored.length ? `<details><summary>Not scored, and why</summary><div class="card sm">${x.not_scored.map(n => `<div>${n.n}: ${esc(n.why)}</div>`).join("")}</div></details>` : "";
    return { html: `<h1>Scores</h1><p class="lead">The Brier score measures how far each forecast was from what happened. 0 is perfect. Always saying 50% gives 0.25. Being certain and wrong gives 1. <b>Lower is better.</b></p>
      <h2>Is the AI beating the market?</h2><div class="card">${verdict(a.against_market)}</div>
      <h2>Automatic questions</h2>${block(a, false)}${not(a)}
      <h2>Is its confidence right?</h2><p class="muted" style="margin-bottom:12px">When the AI says 70%, it should happen about 70% of the time. Dots near the dashed line are good. Bigger dots stand for more questions.</p>
      <div class="card">${a.calibration.length ? `${calibration(a.calibration)}<details><summary>Same numbers as a table</summary><table><tr><th>AI said</th><th>It happened</th><th>Questions</th></tr>${a.calibration.map(p => `<tr><td>${pct(p.said)}</td><td>${pct(p.happened)}</td><td>${p.n}</td></tr>`).join("")}</table></details><p class="muted sm" style="margin-top:10px">${esc(a.label)}: ${plural(a.n, "scored question")}.</p>` : `<p class="muted">The chart appears after the first results. 0 scored questions.</p>`}</div>
      ${a.pairs.length ? `<details><summary>Compare the AI's versions</summary><p class="muted sm">The app shows ${a.main}, the main version. The others answer the same questions in the background.</p><div class="card"><table><tr><th>Compared</th><th>Questions</th><th>${a.main}</th><th>Other</th><th></th></tr>${a.pairs.map(p => `<tr><td>${a.main} and ${p.other}</td><td>${p.n}</td><td>${p[a.main].toFixed(3)}</td><td>${p[p.other].toFixed(3)}</td><td class="muted">${esc(p.label)}</td></tr>`).join("")}</table></div></details>` : ""}
      <h2>Your questions</h2><p class="muted" style="margin-bottom:12px">Kept apart from the automatic ones. Opinions and questions whose condition was not met don't count.</p>${block(s.own, true)}${not(s.own)}` };
  },
  async activity() {
    const a = await call("activity");
    return { html: `<h1>Activity</h1><p class="lead">What happened each day, including everything that went wrong. ${plural(a.records, "record")} locked so far.</p>
      <h2>Daily runs</h2><div class="card">${a.days.length ? `<table><tr><th>Day</th><th>Status</th><th>Details</th></tr>${a.days.map(d => `<tr><td>${day(d.day + "T12:00")}</td><td>${dayTag(d.status)}</td><td>${esc(d.note)}</td></tr>`).join("")}</table>` : "No daily run yet."}</div>
      <h2>Problems</h2><div class="card">${a.problems.length ? `<table><tr><th>When</th><th>Where</th><th>What</th></tr>${a.problems.map(p => `<tr><td style="white-space:nowrap">${when(p.at)}</td><td>${esc(p.source)}</td><td>${esc(p.what)}<br><small>${esc(p.error.slice(0, 160))}</small></td></tr>`).join("")}</table>` : "None."}</div>` };
  },
  async ask() {
    const j = await call("job");
    if (j.state === "working") return { html: `<h1>Working on your question</h1><p class="lead">${esc(j.title)}</p><div class="card"><span class="spin"></span><b id="job-step">${esc(j.step)}</b><p class="muted sm" style="margin-top:8px">This takes a few minutes. You can use the other pages, but keep the app open.</p></div>`, ready: watch };
    if (!draft) draft = { step: "type", text: "" };
    return draft.step === "type" ? askType() : draft.step === "pick" ? askPick() : askApprove();
  },
};
function wireDue(after) {
  $$("[data-due]").forEach(c => { wireResults(c, c.dataset.due, after); const l = $("[data-look]", c); if (l) l.onclick = () => busy(l, "Looking", async () => { await call("look_up"); after(); }); });
}

/* --- ask a question --- */
const empty = text => ({ original: text, question: text, deadline: "", decided_by: "", condition: "", opinion: false });
function askType() {
  return { html: `<h1>Ask your own question</h1><p class="lead">Type it the way you would say it. If it is vague, the AI offers clearer versions. Nothing is forecast until you approve the wording.</p>
    <div class="card"><textarea id="text" maxlength="400" aria-label="Your question" placeholder="For example: Will the next iPhone be delayed?">${esc(draft.text)}</textarea>
    <div class="row end"><button class="btn main" id="check">Check my wording</button><button class="btn" id="self">Write it all myself</button></div></div>`,
    ready() { const t = $("#text"); t.focus(); t.oninput = () => draft.text = t.value;
      $("#self").onclick = () => { draft = { ...draft, step: "approve", form: empty(t.value.trim()) }; go("ask"); };
      $("#check").onclick = e => busy(e.target, "Reading your question", async () => {
        const s = await call("suggest", t.value); draft = { step: "pick", text: t.value, s }; if ($("#check")) go("ask"); }); } };
}
function askPick() {
  const s = draft.s, use = v => ({ original: s.original, condition: s.condition, opinion: !s.can_be_scored, question: v.question, deadline: v.deadline, decided_by: v.decided_by });
  return { html: `<button class="link" id="back">‹ Change my question</button><h1 style="margin-top:10px">${!s.can_be_scored ? "This is a matter of opinion" : s.clear ? "Your question is clear" : "Pick a clear version"}</h1>
    <p class="lead">You asked: “${esc(s.original)}”. ${s.clear ? "You can use it as it is, or pick a version below." : s.can_be_scored ? "It needs a deadline and a clear way to decide the outcome." : ""} You can edit the wording next.</p>
    ${s.can_be_scored ? "" : `<div class="card note">The AI can still answer it, but no fact can settle it, so it will be labeled “Opinion, not scored”.</div><br>`}
    ${s.versions.map((v, i) => `<button class="card pick" data-i="${i}"><b>${esc(v.question)}</b><p class="sm" style="margin-top:6px">${esc(v.decided_by)}</p><p class="muted sm">Scored: ${esc(v.scored)}</p></button>`).join("") || (s.can_be_scored ? `<div class="card">The AI found no good version this time. You can write it yourself.</div>` : "")}
    ${s.versions.length && s.versions.length < 3 ? `<p class="muted sm">Only ${s.versions.length} of 3 passed the checks for a real deadline and a clear way to decide.</p>` : ""}
    <div class="row end"><button class="btn" id="mine">${!s.can_be_scored ? "Answer it as an opinion" : s.clear ? "Use my own wording" : "Write my own"}</button></div>`,
    ready() { $("#back").onclick = () => { draft = { step: "type", text: draft.text }; go("ask"); };
      $("#mine").onclick = () => { draft = { ...draft, step: "approve", form: { ...empty(s.original), condition: s.condition, opinion: !s.can_be_scored } }; go("ask"); };
      $$("[data-i]").forEach(b => b.onclick = () => { draft = { ...draft, step: "approve", form: use(s.versions[+b.dataset.i]) }; go("ask"); }); } };
}
function askApprove() {
  const f = draft.form;
  return { html: `<button class="link" id="back">‹ Back</button><h1 style="margin-top:10px">Approve the wording</h1><p class="lead">Edit anything you like. After this it is locked and can't be changed.</p>
    <div class="card"><label for="f-q" style="margin-top:0">Question</label><textarea id="f-q" maxlength="300">${esc(f.question)}</textarea>
    <label class="check"><input type="checkbox" id="f-o" ${f.opinion ? "checked" : ""}> This is a matter of opinion (answered, but not scored)</label>
    <div id="f-scored"><label for="f-d">Deadline</label><input type="date" id="f-d" value="${esc(f.deadline)}">
    <label for="f-r">How is it decided?</label><textarea id="f-r" maxlength="1500" placeholder="For example: YES if Apple's website lists it for sale by the deadline.">${esc(f.decided_by)}</textarea>
    <label for="f-c">Only counts if this happens first (optional)</label><input type="text" id="f-c" maxlength="300" value="${esc(f.condition)}" placeholder="Leave empty for a normal question"></div></div>
    <div class="card"><label class="check" style="margin-top:0"><input type="checkbox" id="f-m"> Add my own prediction before I see the AI's</label>
    <div id="f-mine" hidden><div class="row" style="margin-top:12px"><input type="range" id="f-p" min="0" max="100" value="50" aria-label="Your prediction"><b id="f-pv" style="min-width:48px">50%</b></div><p class="muted sm">Your chance of yes. It is scored next to the AI's.</p></div></div>
    <div class="row end"><button class="btn main" id="start">Approve and forecast</button><span class="muted sm">Takes a few minutes.</span></div>`,
    ready() { const read = () => Object.assign(f, { question: $("#f-q").value, deadline: $("#f-d").value, decided_by: $("#f-r").value, condition: $("#f-c").value, opinion: $("#f-o").checked });
      const show = () => { $("#f-scored").hidden = $("#f-o").checked; $("#f-mine").hidden = !$("#f-m").checked; $("#f-pv").textContent = $("#f-p").value + "%"; }; show();
      page.oninput = () => { if ($("#f-q")) { read(); show(); } };
      $("#back").onclick = () => { read(); draft.step = draft.s ? "pick" : "type"; go("ask"); };
      $("#start").onclick = e => busy(e.target, "Starting", async () => { read();
        await call("start_forecast", { ...f, condition: f.opinion ? "" : f.condition, approved: true, own_prediction: $("#f-m").checked ? +$("#f-p").value : null }); draft = null; watch(); go("ask"); }); } };
}
async function watch() {
  if (watching) return; watching = true; const bar = $("#jobbar");
  try { for (;;) { const j = await call("job");
    if (j.state === "working") { bar.hidden = false; bar.textContent = `Your question: ${j.step}`; const s = $("#job-step"); if (s) s.textContent = j.step; }
    else { bar.hidden = true; if (j.state === "done") { await call("job_seen"); checkRecords(); const here = $("#job-step"); toast(here ? "Your forecast is ready and locked." : "Your forecast is ready. Find it under Forecasts, Your questions."); if (here) go("detail", "own", j.id); }
      if (j.state === "failed") { await call("job_seen"); toast(j.error, true); if ($("#job-step")) page.innerHTML = `<h1>No forecast was made</h1><p class="lead">${esc(j.error)}</p><button class="btn" data-go="ask">Ask another question</button>`; } return; }
    await new Promise(r => setTimeout(r, 1500)); } } catch (e) { bar.hidden = true; toast(e.message, true); } finally { watching = false; }
}

async function checkRecords() {
  try { const i = await call("integrity"), ok = !i.problems.length; $("#lock-dot").className = "dot " + (ok ? "good" : "bad"); $("#lock-text").textContent = ok ? `${i.records} records, none changed` : "A locked record was changed!"; if (!ok) toast(i.problems[0], true); }
  catch (e) { $("#lock-text").textContent = "Records could not be checked"; }
}

/* --- start --- */
$$(".nav").forEach(b => b.onclick = () => go(b.dataset.page));
(async () => {
  if (!window.pywebview?.api?.home) await new Promise(r => addEventListener("pywebviewready", r, { once: true }));
  await Promise.all([go("home"), new Promise(r => setTimeout(r, 700))]);
  $("#splash").classList.add("gone");
  checkRecords();
})();
