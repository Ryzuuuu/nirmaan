// Lender dashboard: loans, review queue, visit verdicts with evidence, engineer review.
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const KEY = "nirmaan.key";
let skill = null;
let refreshTimer = null;
let caseAnchor = null;

async function api(path, opts = {}) {
  const r = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", "X-Lender-Key": sessionStorage.getItem(KEY) || "", ...(opts.headers || {}) },
  });
  if (r.status === 401) { logout(); throw new Error("Signed out"); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `Error ${r.status}`);
  return body;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.hidden = true), 2600);
}
const fmtTime = (iso) => iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
const stageName = (c) => skill?.stages.find((s) => s.code === c)?.name || c || "Not started";
const OUT = { release: ["green", "Released"], hold: ["amber", "On hold"], review: ["blue", "Needs engineer"] };
const STATUS = {
  link_sent: ["grey", "Link sent"], capturing: ["amber", "Borrower recording"], uploaded: ["amber", "Uploaded"],
  analyzing: ["amber", "Analysing"], decided: ["blue", "Decided"], reviewed: ["green", "Reviewed"], failed: ["red", "Failed"],
};
function statusChip(v) {
  if (!v) return `<span class="chip grey">No visit yet</span>`;
  if ((v.status === "decided" || v.status === "reviewed") && v.outcome) {
    const [c, t] = OUT[v.outcome];
    return `<span class="chip ${c}">${t}</span>`;
  }
  const [c, t] = STATUS[v.status] || ["grey", v.status];
  return `<span class="chip ${c}">${t}</span>`;
}

// ------------------------------------------------------------------ auth
function logout() {
  sessionStorage.removeItem(KEY);
  $("#shell").hidden = true;
  $("#login").hidden = false;
}
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  sessionStorage.setItem(KEY, $("#key").value.trim().replace(/[‐-—−]/g, "-").replace(/\s+/g, ""));
  try { await boot(); } catch (err) { $("#login-err").textContent = "That key did not work."; }
});
$("#logout").addEventListener("click", logout);

async function boot() {
  const me = await api("/api/me");
  skill = await api("/api/skills/lender-default");
  $("#ai-mode").textContent = me.ai === "mock" ? "AI: mock mode" : "AI: Gemini";
  $("#login").hidden = true;
  $("#shell").hidden = false;
  route();
}
window.addEventListener("hashchange", route);

async function route() {
  clearTimeout(refreshTimer);
  const h = location.hash.slice(1) || "/";
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on",
    (h === "/" && a.dataset.nav === "home") || (h.length > 1 && a.dataset.nav !== "home" && h.startsWith("/" + a.dataset.nav))));
  try {
    if (h.startsWith("/case/")) await caseView(h.split("/")[2]);
    else if (h.startsWith("/review")) await reviewView();
    else if (h.startsWith("/risk")) await riskView();
    else if (h.startsWith("/analytics")) await analyticsView();
    else if (h.startsWith("/ask") || h.startsWith("/copilot")) await askView();
    else await homeView();
  } catch (e) {
    if (e.message !== "Signed out") $("#view").innerHTML = `<div class="card empty">${esc(e.message)}</div>`;
  }
}

// ------------------------------------------------------------------ home
async function homeView() {
  const [stats, cases] = await Promise.all([api("/api/stats"), api("/api/cases")]);
  $("#review-count").textContent = stats.needs_review || "";
  const tat = stats.median_decision_s == null ? "None yet" : stats.median_decision_s < 90 ? `${Math.round(stats.median_decision_s)} s` : `${Math.round(stats.median_decision_s / 60)} min`;
  $("#view").innerHTML = `
    <div class="head"><div><h1>Loans under construction</h1><p>Every instalment, verified from the borrower's phone.</p></div>
      <button class="btn brick" id="new-case">New loan</button></div>
    <div class="stats">
      <div class="stat"><b>${stats.cases}</b><span>Active loans</span></div>
      <div class="stat"><b>${stats.awaiting_capture}</b><span>Waiting for borrower</span></div>
      <div class="stat"><b>${stats.needs_review}</b><span>Need an engineer</span></div>
      <div class="stat"><b>${stats.released}</b><span>Instalments released</span></div>
      <div class="stat"><b>${tat}</b><span>Median upload to decision</span></div>
    </div>
    <div class="card">
      ${cases.length ? `<table><thead><tr><th>Borrower</th><th>Loan</th><th>Stage reached</th><th>Latest visit</th><th>Updated</th></tr></thead><tbody>
      ${cases.map((c) => `<tr class="link" tabindex="0" role="link" data-id="${esc(c.id)}">
        <td><b>${esc(c.borrower_name)}</b><div class="sub">${esc(c.address || "")}</div></td>
        <td>${esc(c.loan_ref)}</td>
        <td>${c.current_stage ? `${esc(c.current_stage)} · ${esc(stageName(c.current_stage))}` : `<span class="sub">Not verified yet</span>`}</td>
        <td>${statusChip(c.latest_visit)}${c.latest_visit ? `<div class="sub">for ${esc(c.latest_visit.required_stage)}</div>` : ""}</td>
        <td class="sub">${fmtTime(c.latest_visit?.created_at || c.created_at)}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">No loans yet. Add one to send your first site visit link.</div>`}
    </div>`;
  $("#new-case").onclick = newCaseModal;
  document.querySelectorAll("tr.link").forEach((tr) => (tr.onclick = () => (location.hash = `/case/${tr.dataset.id}`)));
}

function newCaseModal() {
  openModal(`<form class="modal" id="f">
    <h2>New loan</h2>
    <div><label class="field">Borrower name</label><input type="text" name="borrower_name" required maxlength="120"></div>
    <div class="row2">
      <div><label class="field">Loan reference</label><input type="text" name="loan_ref" required maxlength="60"></div>
      <div><label class="field">Phone</label><input type="tel" name="borrower_phone" maxlength="20"></div>
    </div>
    <div><label class="field">Site address</label><input type="text" name="address" maxlength="300"></div>
    <div class="row2">
      <div><label class="field">Plot latitude</label><input type="number" step="any" name="plot_lat" placeholder="22.5726"></div>
      <div><label class="field">Plot longitude</label><input type="number" step="any" name="plot_lng" placeholder="88.3639"></div>
    </div>
    <div><label class="field">Sanctioned amount (₹)</label><input type="number" name="sanctioned_amount" min="0" step="1000" placeholder="2000000"></div>
    <div><label class="field">Borrower's language</label><select name="language"><option value="hi">Hindi</option><option value="bn">Bengali</option><option value="en">English</option></select></div>
    <div class="modal-actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn brick">Create loan</button></div>
  </form>`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    ["plot_lat", "plot_lng", "borrower_phone"].forEach((k) => { if (d[k] === "") d[k] = null; });
    if (d.plot_lat) d.plot_lat = Number(d.plot_lat);
    if (d.plot_lng) d.plot_lng = Number(d.plot_lng);
    d.sanctioned_amount = d.sanctioned_amount ? Number(d.sanctioned_amount) : null;
    try {
      const c = await api("/api/cases", { method: "POST", body: JSON.stringify(d) });
      closeModal();
      location.hash = `/case/${c.id}`;
    } catch (err) { toast(err.message); }
  };
}

// ------------------------------------------------------------------ review queue
async function reviewView() {
  const cases = await api("/api/cases");
  const pending = cases.filter((c) => c.latest_visit && c.latest_visit.status === "decided" && c.latest_visit.outcome === "review");
  $("#review-count").textContent = pending.length || "";
  $("#view").innerHTML = `
    <div class="head"><div><h1>Review queue</h1><p>Only the visits the system was not sure about. Everything else was decided automatically.</p></div></div>
    <div class="card">${pending.length ? `<table><thead><tr><th>Borrower</th><th>Loan</th><th>Needed</th><th>Waiting since</th></tr></thead><tbody>
      ${pending.map((c) => `<tr class="link" tabindex="0" role="link" data-id="${esc(c.id)}"><td><b>${esc(c.borrower_name)}</b></td><td>${esc(c.loan_ref)}</td>
      <td>${esc(c.latest_visit.required_stage)} · ${esc(stageName(c.latest_visit.required_stage))}</td><td class="sub">${fmtTime(c.latest_visit.created_at)}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">Nothing waiting. Every recent visit was decided automatically.</div>`}</div>`;
  document.querySelectorAll("tr.link").forEach((tr) => (tr.onclick = () => (location.hash = `/case/${tr.dataset.id}`)));
}

// ------------------------------------------------------------------ case
async function caseView(id) {
  const { case: c, visits, events, ledger, risk, plan_url, anchor } = await api(`/api/cases/${id}`);
  caseAnchor = anchor;
  const pendingVisit = visits.find((v) => ["link_sent", "capturing", "uploaded", "analyzing"].includes(v.status));
  const needed = pendingVisit?.required_stage;
  const cur = skill.stages.findIndex((s) => s.code === c.current_stage);
  $("#view").innerHTML = `
    <a class="back" href="#/">← All loans</a>
    <div class="head"><div><h1>${esc(c.borrower_name)}</h1>
      <p>${esc(c.loan_ref)} · ${esc(c.address || "No address")} · ${{ hi: "Hindi", bn: "Bengali", en: "English" }[c.language]}${c.anchor_visit_id ? " · Anchor set" : ""}</p></div>
      <div class="head-actions">${riskChip(risk)}<button class="btn brick" id="new-visit">Request site visit</button></div></div>
    ${risk.flags.length ? `<div class="card flags"><b>Risk signals</b><ul>${risk.flags.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>` : ""}
    <div class="card"><h2>Construction progress</h2>
      <div class="tracker">${skill.stages.map((s, i) => `<div class="${i <= cur ? "done" : ""} ${s.code === needed ? "need" : ""}"><i></i>${esc(s.code)}<br>${esc(s.name)}</div>`).join("")}</div>
    </div>
    <div class="grid2 tight">
      <div class="card"><h2>Disbursement ledger</h2>${ledgerTable(ledger)}</div>
      <div class="card"><h2>Approved plan</h2>${planBlock(c, plan_url)}</div>
    </div>
    ${visits.length ? visits.map(visitCard).join("") : `<div class="card empty">No site visits yet. Request one and the borrower gets a link on their phone.</div>`}
    <div class="card"><h2>Audit trail</h2><ul class="timeline">${events.map((e) => `<li><time>${fmtTime(e.at)}</time><span><b>${esc(e.type.replaceAll("_", " "))}</b> by ${esc(e.actor)}${e.detail?.outcome ? ` · ${esc(e.detail.outcome)}` : ""}${e.detail?.note ? ` · “${esc(e.detail.note)}”` : ""}</span></li>`).join("")}</ul></div>`;

  $("#new-visit").onclick = () => newVisitModal(c);
  const pf = $("#plan-file");
  if (pf) pf.onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    toast("Reading the plan with Gemini");
    try {
      await api(`/api/cases/${id}/plan`, { method: "POST", body: f, headers: { "Content-Type": f.type || "application/pdf" } });
      toast("Plan read");
      caseView(id);
    } catch (err) { toast(err.message); }
  };
  document.querySelectorAll("[data-report]").forEach((b) => (b.onclick = async () => {
    const { url } = await api(`/api/visits/${b.dataset.report}/report-link`, { method: "POST" });
    window.open(url, "_blank", "noopener");
  }));
  document.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => { navigator.clipboard.writeText(b.dataset.copy); toast("Link copied"); }));
  document.querySelectorAll("form.review").forEach((f) => (f.onsubmit = (e) => submitReview(e, id)));
  document.querySelectorAll("[data-reanalyze]").forEach((b) => (b.onclick = async () => {
    await api(`/api/visits/${b.dataset.reanalyze}/reanalyze`, { method: "POST" });
    toast("Analysis restarted");
    caseView(id);
  }));
  if (pendingVisit) refreshTimer = setTimeout(() => location.hash === `#/case/${id}` && caseView(id), 4000);
}

function visitCard(v) {
  const head = `<div class="visit-head"><h3>Visit for ${esc(v.required_stage)} · ${esc(stageName(v.required_stage))}${v.instalment ? ` · instalment ${v.instalment}` : ""}</h3>
    <span>${statusChip({ status: v.status, outcome: v.decision?.outcome })} <span class="sub">${fmtTime(v.created_at)}</span></span></div>`;
  if (["link_sent", "capturing"].includes(v.status)) {
    return `<div class="card">${head}<p class="sub">${v.status === "capturing" ? "The borrower is recording right now." : "Waiting for the borrower to open the link."}</p>
      <div class="linkbox"><input type="text" readonly value="${esc(v.capture_url)}"><button class="btn small ghost" data-copy="${esc(v.capture_url)}">Copy</button>
      <a class="btn small" target="_blank" rel="noopener" href="${esc(v.capture_url)}">Open</a></div></div>`;
  }
  if (["uploaded", "analyzing"].includes(v.status)) return `<div class="card">${head}<p class="sub">Gemini is reviewing the walkaround. This page updates by itself.</p></div>`;
  if (v.status === "failed") return `<div class="card">${head}<p>${esc(v.error)}</p><button class="btn small ghost" data-reanalyze="${esc(v.id)}">Try analysis again</button></div>`;

  const d = v.decision, j = v.judge, sc = v.sceptic, m = v.match || {}, q = v.quality || {};
  const pct = Math.round((d.confidence || 0) * 100);
  const big = { release: "Release instalment", hold: "Hold instalment", review: "Send to engineer" }[d.outcome];
  const canReview = v.status === "decided";
  const then = caseAnchor && caseAnchor.id !== v.id ? (caseAnchor.evidence || []).find((e) => e.url) : null;
  const nowEv = (v.evidence || []).find((e) => e.url);
  const compare = then && nowEv ? `<div class="compare"><figure><img src="${esc(then.url)}" alt="Anchor visit"><figcaption>Anchor visit · ${esc(caseAnchor.decision?.stage || "")}</figcaption></figure>
    <figure><img src="${esc(nowEv.url)}" alt="This visit"><figcaption>This visit · ${esc(d.stage)}</figcaption></figure></div>` : "";
  return `<div class="card">${head}
    <div class="row-actions"><button class="btn small ghost" data-report="${esc(v.id)}">Audit report</button></div>
    ${compare}
    <div class="verdict ${d.outcome}">
      <div><div class="big">${big}${d.decided_by === "engineer" ? " · by engineer" : ""}</div><div>Stage seen: <b>${esc(d.stage)} · ${esc(stageName(d.stage))}</b>${j ? ` · ${j.floors_visible} floor${j.floors_visible === 1 ? "" : "s"}` : ""}</div></div>
      <div class="conf"><span class="sub">Confidence</span> <b>${pct}%</b><div class="meter"><b style="width:${pct}%"></b></div></div>
      <ul>${d.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    </div>
    <div class="grid2">
      <div>
        <h2>Evidence</h2>
        <div class="evidence">${v.evidence.map((e) => `<figure class="ev">${e.url ? `<img loading="lazy" src="${esc(e.annotated_url || e.url)}" alt="${esc(e.element)}">` : ""}<div><span class="ts">${esc(e.timestamp)}</span><b>${esc(e.element)}</b><br><span class="sub">${esc(e.note)}</span></div></figure>`).join("")}</div>
        ${j?.advisory_observations?.length ? `<p class="sub" style="margin-top:12px"><b>Advisory, for an engineer:</b> ${j.advisory_observations.map(esc).join(" · ")}</p>` : ""}
        ${j?.missing_for_next_stage?.length ? `<p class="sub"><b>Missing for next stage:</b> ${j.missing_for_next_stage.map(esc).join(" · ")}</p>` : ""}
      </div>
      <div>
        <h2>Checks</h2>
        <div class="checks">${d.checks.map((c) => `<div class="check ${c.status}"><span class="dot">${{ pass: "✓", warn: "!", fail: "×" }[c.status]}</span><b>${esc(c.name)}</b><span>${esc(c.detail)}</span></div>`).join("")}</div>
        ${sc && sc.signals.length ? `<h2 style="margin-top:16px">Fraud signals</h2><ul class="signals">${sc.signals.map((s) => `<li><span class="ts">${esc(s.timestamp)}</span> ${esc(s.description)}</li>`).join("")}</ul>` : ""}
      </div>
    </div>
    <div class="grid2" style="margin-top:18px">
      <div>${v.video_url ? `<video class="walk" controls preload="metadata" src="${esc(v.video_url)}"></video>` : ""}</div>
      <div>
        <dl class="kv">
          <dt>Anchor match</dt><dd>${m.anchor_similarity != null ? m.anchor_similarity.toFixed(3) : "No anchor yet"}</dd>
          <dt>Distance to plot</dt><dd>${m.distance_m != null ? `${Math.round(m.distance_m)} m` : "Unknown"}</dd>
          <dt>Video</dt><dd>${q.duration_s ?? "?"} s · ${Math.round((q.dark_ratio || 0) * 100)}% dark · ${Math.round((q.blurry_ratio || 0) * 100)}% blurry</dd>
          <dt>Decision time</dt><dd>${v.timings?.total_s ?? "?"} s</dd>
          <dt>Models that answered</dt><dd>${Object.keys(v.usage?.models || {}).map(esc).join(", ") || "None"}</dd>
          <dt>Model usage</dt><dd>${(v.usage?.input_tokens || 0).toLocaleString("en-IN")} in · ${(v.usage?.output_tokens || 0).toLocaleString("en-IN")} out${v.usage?.cost_inr != null ? ` · ₹${v.usage.cost_inr}` : ""}</dd>
        </dl>
        ${v.borrower_message ? `<p class="sub" style="margin:14px 0 6px">Message sent to the borrower</p><div class="msg">${esc(v.borrower_message)}</div>` : ""}
      </div>
    </div>
    ${canReview ? `<form class="review" data-visit="${esc(v.id)}">
      <div><label class="field">Engineer</label><input type="text" name="reviewer" required maxlength="60" placeholder="Your name"></div>
      <div><label class="field">Note</label><input type="text" name="note" maxlength="500" placeholder="What you checked"></div>
      <button class="btn green" name="outcome" value="release">Release</button>
      <button class="btn ghost" name="outcome" value="hold">Hold</button>
      <label class="anchor"><input type="checkbox" name="set_anchor" ${!v.match?.anchor_similarity ? "checked" : ""}> Use this visit as the anchor that later visits are matched against</label>
    </form>` : v.review ? `<p class="sub" style="margin-top:14px">Reviewed by <b>${esc(v.review.reviewer)}</b>: ${esc(v.review.note || v.review.outcome)}</p>` : ""}
  </div>`;
}

async function submitReview(e, caseId) {
  e.preventDefault();
  const f = e.target;
  const fd = new FormData(f);
  const body = { reviewer: fd.get("reviewer"), note: fd.get("note"), outcome: e.submitter.value, set_anchor: !!fd.get("set_anchor") };
  try {
    await api(`/api/visits/${f.dataset.visit}/review`, { method: "POST", body: JSON.stringify(body) });
    toast(body.outcome === "release" ? "Instalment released" : "Instalment on hold");
    caseView(caseId);
  } catch (err) { toast(err.message); }
}

function newVisitModal(c) {
  const cur = skill.stages.findIndex((s) => s.code === c.current_stage);
  const next = skill.stages[Math.min(cur + 1, skill.stages.length - 1)]?.code || "S1";
  openModal(`<form class="modal" id="f">
    <h2>Request a site visit</h2>
    <p class="sub" style="margin:0">${esc(c.borrower_name)} gets a link. A voice guides them through a two minute walkaround in their language.</p>
    <div class="row2">
      <div><label class="field">Stage this instalment needs</label><select name="required_stage">${skill.stages.slice(1).map((s) => `<option value="${s.code}" ${s.code === next ? "selected" : ""}>${s.code} · ${esc(s.name)} (${s.payout_percent}%)</option>`).join("")}</select></div>
      <div><label class="field">Instalment number</label><input type="number" name="instalment" min="1" max="20" value="${Math.max(1, cur + 1)}"></div>
    </div>
    <div><label class="field">Internal note</label><input type="text" name="note" maxlength="300"></div>
    <div class="modal-actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn brick">Create link</button></div>
  </form>`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    d.instalment = d.instalment ? Number(d.instalment) : null;
    try {
      const v = await api(`/api/cases/${c.id}/visits`, { method: "POST", body: JSON.stringify(d) });
      const wa = c.borrower_phone ? `https://wa.me/${encodeURIComponent(c.borrower_phone.replace(/\D/g, ""))}?text=${encodeURIComponent(v.share_text)}` : `https://wa.me/?text=${encodeURIComponent(v.share_text)}`;
      $("#modal-body").innerHTML = `<div class="modal"><h2>Link ready</h2>
        <p class="sub" style="margin:0">Send this to the borrower. It works on any phone browser and expires in 72 hours.</p>
        <div class="linkbox"><input type="text" readonly value="${esc(v.capture_url)}"><button class="btn small ghost" id="cp">Copy</button></div>
        <div class="modal-actions"><a class="btn ghost" target="_blank" rel="noopener" href="${esc(v.capture_url)}">Open as borrower</a><a class="btn green" target="_blank" rel="noopener" href="${esc(wa)}">Send on WhatsApp</a><button class="btn" data-close>Done</button></div></div>`;
      $("#cp").onclick = () => { navigator.clipboard.writeText(v.capture_url); toast("Link copied"); };
      wireClose();
      caseView(c.id);
    } catch (err) { toast(err.message); }
  };
}

function openModal(html) {
  $("#modal-body").innerHTML = html;
  wireClose();
  $("#modal").showModal();
}
function wireClose() { document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeModal)); }
function closeModal() { $("#modal").close(); }

if (sessionStorage.getItem(KEY)) boot().catch(logout);
else logout();


// ------------------------------------------------------------------ shared bits for the new views
const inr = (n) => n == null ? "Not set" : "₹" + Math.round(n).toLocaleString("en-IN");
function riskChip(r) {
  const c = { low: "green", medium: "amber", high: "red" }[r.level];
  return `<span class="chip ${c}">Risk ${r.score} · ${r.level}</span>`;
}
function ledgerTable(lg) {
  const bar = `<div class="ledger-bar"><b style="width:${lg.released_pct}%"></b></div>
    <p class="sub" style="margin:6px 0 12px">${lg.released_pct}% released${lg.sanctioned ? ` · ${inr(lg.released_amount)} of ${inr(lg.sanctioned)}` : ""}</p>`;
  return bar + `<table class="compact"><tbody>${lg.rows.map((r) => `<tr><td><b>${esc(r.stage)}</b> ${esc(r.name)}</td><td>${r.percent}%</td>
    <td>${r.amount != null ? inr(r.amount) : ""}</td><td><span class="chip ${{ released: "green", pending: "amber", future: "grey" }[r.status]}">${r.status}</span></td></tr>`).join("")}</tbody></table>`;
}
function planBlock(c, url) {
  const p = c.plan_facts;
  const up = `<label class="btn small ghost upload">${p ? "Replace plan" : "Upload approved plan"}<input type="file" id="plan-file" accept="application/pdf,image/*" hidden></label>`;
  if (!p) return `<p class="sub">Upload the sanctioned drawing. Gemini reads the approved floors and layout once, and every visit is checked against it, so extra floors built without approval are flagged.</p>${up}`;
  return `<dl class="kv"><dt>Floors approved</dt><dd><b>${p.floors_approved}</b></dd><dt>Footprint</dt><dd>${esc(p.footprint_shape)}</dd>
    ${p.approx_built_up_sqft ? `<dt>Built up area</dt><dd>${p.approx_built_up_sqft} sq ft per floor</dd>` : ""}
    <dt>Rooms</dt><dd>${p.rooms.map(esc).join(", ")}</dd><dt>Inspector notes</dt><dd>${esc(p.notes)}</dd></dl>
    <div style="display:flex;gap:8px;margin-top:12px">${url ? `<a class="btn small ghost" target="_blank" rel="noopener" href="${esc(url)}">View plan</a>` : ""}${up}</div>`;
}

// ------------------------------------------------------------------ portfolio risk
async function riskView() {
  const rows = await api("/api/risk");
  $("#view").innerHTML = `
    <div class="head"><div><h1>Portfolio risk</h1><p>Every signal is explained. Nothing here is a black box score.</p></div></div>
    <div class="card">${rows.length ? `<table><thead><tr><th>Borrower</th><th>Risk</th><th>Signals</th><th>Stage</th><th>Released</th></tr></thead><tbody>
    ${rows.map((r) => `<tr class="link" tabindex="0" role="link" data-id="${esc(r.case_id)}"><td><b>${esc(r.borrower)}</b><div class="sub">${esc(r.loan_ref)}</div></td>
      <td>${riskChip(r)}</td><td>${r.flags.length ? r.flags.map(esc).join("<br>") : `<span class="sub">No signals</span>`}</td>
      <td>${esc(r.current_stage || "None")}</td><td>${r.released_pct}%<div class="sub">${r.sanctioned ? inr(r.released_amount) : ""}</div></td></tr>`).join("")}
    </tbody></table>` : `<div class="empty">No loans yet.</div>`}</div>`;
  document.querySelectorAll("tr.link").forEach((tr) => (tr.onclick = () => (location.hash = `/case/${tr.dataset.id}`)));
}

// ------------------------------------------------------------------ analytics
function bars(days) {
  const W = 760, Hh = 160, n = days.length, bw = W / n;
  const max = Math.max(1, ...days.map((d) => d.release + d.hold + d.review));
  const cols = { release: "#188038", hold: "#e67e4d", review: "#1a73e8" };
  let g = "";
  days.forEach((d, i) => {
    let y = Hh;
    for (const k of ["release", "hold", "review"]) {
      const h = (d[k] / max) * (Hh - 10);
      if (h > 0) { y -= h; g += `<rect x="${i * bw + 2}" y="${y}" width="${bw - 4}" height="${h}" rx="2" fill="${cols[k]}"><title>${d.date}: ${d[k]} ${k}</title></rect>`; }
    }
  });
  const lbl = days.filter((_, i) => i % 7 === 0).map((d, j) => `<text x="${j * 7 * bw + 2}" y="${Hh + 16}" font-size="11" fill="#5f6b7a">${d.date.slice(5)}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${Hh + 22}" width="100%" role="img" aria-label="Decisions per day">${g}${lbl}</svg>
    <div class="legend"><span><i style="background:#188038"></i>Released</span><span><i style="background:#e67e4d"></i>Held</span><span><i style="background:#1a73e8"></i>Engineer</span></div>`;
}
async function analyticsView() {
  const a = await api("/api/analytics?days=30");
  const tat = a.median_decision_s == null ? "None yet" : a.median_decision_s < 90 ? `${Math.round(a.median_decision_s)} s` : `${Math.round(a.median_decision_s / 60)} min`;
  const checks = Object.entries(a.checks);
  $("#view").innerHTML = `
    <div class="head"><div><h1>Analytics</h1><p>Last 30 days, straight from every recorded decision.</p></div></div>
    <div class="stats">
      <div class="stat"><b>${a.decided}</b><span>Visits decided</span></div>
      <div class="stat"><b>${a.auto_rate == null ? "None" : Math.round(a.auto_rate * 100) + "%"}</b><span>Decided without an engineer</span></div>
      <div class="stat"><b>${a.fraud_caught}</b><span>Fake captures caught</span></div>
      <div class="stat"><b>${tat}</b><span>Median upload to decision</span></div>
      <div class="stat"><b>${inr(a.released)}</b><span>Released of ${inr(a.sanctioned)}</span></div>
    </div>
    <div class="card"><h2>Decisions per day</h2>${bars(a.days)}</div>
    <div class="grid2 tight">
      <div class="card"><h2>Which checks fail most</h2><table class="compact"><thead><tr><th>Check</th><th>Pass</th><th>Warn</th><th>Fail</th></tr></thead><tbody>
        ${checks.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v.pass}</td><td>${v.warn}</td><td>${v.fail}</td></tr>`).join("")}</tbody></table></div>
      <div class="card"><h2>Portfolio health</h2><dl class="kv"><dt>Low risk</dt><dd>${a.risk_levels.low}</dd><dt>Medium risk</dt><dd>${a.risk_levels.medium}</dd>
        <dt>High risk</dt><dd>${a.risk_levels.high}</dd><dt>Tokens per check</dt><dd>${a.tokens_per_check?.toLocaleString("en-IN") ?? "None"}</dd>
        <dt>Learning loop</dt><dd>${a.lessons.total} engineer decisions recorded, ${a.lessons.disagreements} corrections. The latest ${a.lessons.in_prompt} guide every new judgement.</dd></dl></div>
    </div>`;
}

// ------------------------------------------------------------------ copilot
// Small, safe markdown: escape first, then bold and line breaks. Model text never becomes raw HTML.
const md = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^\s*[-*] /gm, "• ").replace(/\n/g, "<br>");
let chat = [];
async function askView() {
  const ideas = ["Which loans should I worry about?", "What is waiting for an engineer?", "How much have we disbursed?", "Which loan has the highest risk?"];
  $("#view").innerHTML = `
    <div class="head"><div><h1>Ask Gemini</h1><p>Ask about your portfolio in plain language. Gemini answers only from your own loan data, by calling tools on it.</p></div></div>
    <div class="card chat"><div class="msgs" id="msgs"></div>
      <div class="ideas">${ideas.map((q) => `<button class="chip grey idea">${esc(q)}</button>`).join("")}</div>
      <form id="ask" class="ask"><input type="text" id="q" placeholder="Ask anything about your loans" autocomplete="off"><button class="btn brick">Ask</button></form></div>`;
  const render = () => {
    $("#msgs").innerHTML = chat.map((m) => `<div class="msg-row ${m.role}"><div class="bubble">${md(m.text)}</div></div>`).join("")
      || `<p class="sub">Try one of the questions below.</p>`;
    $("#msgs").scrollTop = 1e9;
  };
  const ask = async (q) => {
    if (!q.trim()) return;
    chat.push({ role: "user", text: q });
    chat.push({ role: "model", text: "Thinking…" });
    render();
    try {
      const { answer } = await api("/api/copilot", { method: "POST", body: JSON.stringify({ question: q, history: chat.slice(0, -2) }) });
      chat[chat.length - 1].text = answer;
    } catch (e) { chat[chat.length - 1].text = e.message; }
    render();
  };
  render();
  $("#ask").onsubmit = (e) => { e.preventDefault(); const q = $("#q").value; $("#q").value = ""; ask(q); };
  document.querySelectorAll(".idea").forEach((b) => (b.onclick = () => ask(b.textContent)));
}

// Accessibility: table rows that open a loan also open with Enter or Space for keyboard and screen reader users.
document.addEventListener("keydown", (e) => {
  const row = e.target.closest?.("tr.link");
  if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); row.click(); }
});
