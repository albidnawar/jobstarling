"use strict";
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const STATUS = ["Not Applied","Applied","Interview","Offer","Rejected","Not Interested"];
const api = async (url, opts = {}) => {
  const o = {...opts};
  if (o.body && !(o.body instanceof FormData)) { o.body = JSON.stringify(o.body); o.headers = {"Content-Type": "application/json"}; }
  const r = await fetch(url, o);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
};
let JOBS = [], MIN_SCORE = 40, SOURCES = [], wasRunning = false;

// ------------------------------------------------------------------ theme, tabs, toast, tooltip
const root = document.documentElement;
if (localStorage.getItem("jf-theme")) root.dataset.theme = localStorage.getItem("jf-theme");
$("#theme").onclick = () => {
  root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light"; localStorage.setItem("jf-theme", root.dataset.theme); renderDashboard();
};
function showTab(name) {
  $$(".tabs button").forEach(b => { const on = b.dataset.tab === name;
    b.classList.toggle("active", on); b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
  $$(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + name));
  location.hash = name;
  $("#crumb").textContent = $(`#tabbtn-${name} span`).textContent; window.scrollTo({top: 0});
  if (name === "sources") loadSources();
  if (name === "discover") loadSuggestions();
  if (name === "cv") loadProfile();
  if (name === "dashboard") renderDashboard();
}
$$(".tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));
$(".tabs").addEventListener("keydown", e => { // arrow keys move between tabs (WAI-ARIA tabs pattern)
  const tabs = $$(".tabs button"), i = tabs.indexOf(document.activeElement);
  const j = {ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: tabs.length - 1}[e.key];
  if (i < 0 || j === undefined) return;
  e.preventDefault(); const t = tabs[(j + tabs.length) % tabs.length]; t.focus(); showTab(t.dataset.tab);
});
// rows that open a job: Enter or Space works like a click
const keyOpen = el => el.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); el.click(); } });
$("#run-pill").onclick = () => { showTab("dashboard"); setTimeout(() => $("#progress-card").scrollIntoView({behavior: "smooth", block: "start"}), 50); };

let toastT;
function toast(msg, action) {
  const t = $("#toast");
  t.innerHTML = `<span>${esc(msg)}</span>` + (action ? `<button type="button">${esc(action.label)}</button>` : "");
  if (action) t.querySelector("button").onclick = () => { action.fn(); t.classList.remove("show"); };
  t.classList.add("show"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), action ? 8000 : 3500);
}
const tip = $("#tip");
function moveTip(e) {
  const r = tip.getBoundingClientRect(); let x = e.clientX + 14, y = e.clientY + 14;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
function bindTips(el) {
  el.querySelectorAll("[data-tip]").forEach(n => {
    n.addEventListener("mouseenter", e => { tip.innerHTML = n.dataset.tip; tip.style.opacity = 1; moveTip(e); });
    n.addEventListener("mousemove", moveTip);
    n.addEventListener("mouseleave", () => tip.style.opacity = 0);
    n.addEventListener("focus", () => { const b = n.getBoundingClientRect(); tip.innerHTML = n.dataset.tip; tip.style.opacity = 1; moveTip({clientX: b.right, clientY: b.top}); });
    n.addEventListener("blur", () => tip.style.opacity = 0);
  });
}

// ------------------------------------------------------------------ charts (single series -> one color)
function hbar(el, items, o = {}) {
  if (!items.length || !items.some(d => d.v)) { el.innerHTML = `<div class="empty">${o.empty || "No data yet"}</div>`; return; }
  const W = el.clientWidth || 520, labelW = o.labelW || 150, rowH = 26, barH = 14, H = items.length * rowH + 4;
  const max = o.max || Math.max(...items.map(d => d.v), 1), plotW = Math.max(60, W - labelW - 48), fmt = o.fmt || (v => v);
  let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(o.label || "")}"><line class="baseline" x1="${labelW}" x2="${labelW}" y1="0" y2="${H - 2}"/>`;
  items.forEach((d, i) => {
    const y = i * rowH + 4, w = d.v > 0 ? Math.max(3, d.v / max * plotW) : 0, r = Math.min(4, w / 2);
    const label = d.k.length > 22 ? d.k.slice(0, 21) + "…" : d.k;
    s += `<rect class="hit" x="0" y="${y - 4}" width="${W}" height="${rowH}" tabindex="0" data-tip="${esc(d.tip || `${esc(d.k)}: <b>${fmt(d.v)}</b>`)}"/>`;
    s += `<text x="${labelW - 8}" y="${y + barH - 2}" text-anchor="end">${esc(label)}</text>`;
    if (w) s += `<path class="bar${d.hi ? " hi" : ""}" pointer-events="none" d="M${labelW},${y} h${w - r} a${r},${r} 0 0 1 ${r},${r} v${barH - 2 * r} a${r},${r} 0 0 1 -${r},${r} h-${w - r} z"/>`;
    s += `<text class="val" pointer-events="none" x="${labelW + w + 6}" y="${y + barH - 2}">${fmt(d.v)}</text>`;
  });
  el.innerHTML = s + "</svg>"; bindTips(el);
}
function vbar(el, items, o = {}) {
  if (!items.some(d => d.v)) { el.innerHTML = `<div class="empty">${o.empty || "No data yet"}</div>`; return; }
  const W = el.clientWidth || 520, H = o.h || 190, padL = 30, padB = 24, padT = 18, plotH = H - padB - padT, plotW = W - padL - 4;
  const max = Math.max(...items.map(d => d.v), 1), nice = max <= 5 ? max : Math.ceil(max / 5) * 5, ticks = nice <= 5 ? nice : 4;
  const step = plotW / items.length, bw = Math.max(4, Math.min(o.barW || 28, step * 0.6));
  let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(o.label || "")}">`;
  for (let t = 0; t <= ticks; t++) {
    const v = Math.round(nice / ticks * t), y = padT + plotH - v / nice * plotH;
    s += `<line class="${t ? "gridline" : "baseline"}" x1="${padL}" x2="${W}" y1="${y}" y2="${y}"/><text x="${padL - 6}" y="${y + 4}" text-anchor="end" style="font-variant-numeric:tabular-nums">${v}</text>`;
  }
  const every = Math.ceil(items.length / (o.maxLabels || 8));
  items.forEach((d, i) => {
    const x = padL + i * step + (step - bw) / 2, h = d.v / nice * plotH, hi = d.hi ? " hi" : "";
    s += `<rect class="hit" x="${padL + i * step}" y="${padT}" width="${step}" height="${plotH}" tabindex="0" data-tip="${esc(d.tip || `${esc(d.k)}: <b>${d.v}</b>`)}"/>`;
    if (h > 0) { const r = Math.min(4, bw / 2, h), hb = d.part ? Math.min(h, d.part / nice * plotH) : 0;
      s += `<path class="bar${hi}" pointer-events="none" d="M${x},${padT + plotH} v${-(h - r)} a${r},${r} 0 0 1 ${r},${-r} h${bw - 2 * r} a${r},${r} 0 0 1 ${r},${r} v${h - r} z"/>`;
      if (hb > 0) s += `<rect class="bar hi" pointer-events="none" x="${x}" y="${padT + plotH - hb}" width="${bw}" height="${hb}"${hb >= h - 1 ? ` rx="${r}"` : ""}/>`; }
    if (o.showVals && d.v) s += `<text class="val${hi}" pointer-events="none" x="${x + bw / 2}" y="${padT + plotH - h - 5}" text-anchor="middle">${d.v}</text>`;
    if (o.allLabels || i % every === 0) s += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${esc(d.label ?? d.k)}</text>`;
  });
  el.innerHTML = s + "</svg>"; bindTips(el);
}
const countBy = (list, key) => list.reduce((m, j) => m.set(j[key] || "Unknown", (m.get(j[key] || "Unknown") || 0) + 1), new Map());

// ------------------------------------------------------------------ jobs data
async function loadJobs() {
  const d = await api("/api/jobs");
  JOBS = d.jobs; MIN_SCORE = d.min_score;
  fillFilters(); renderDashboard(); renderTable();
}
function fillFilters() {
  const set = (id, vals, order) => {
    const sel = $(id), cur = sel.value;
    sel.querySelectorAll("option:not(:first-child)").forEach(o => o.remove());
    [...new Set(vals.filter(Boolean))].sort((a, b) => order ? order.indexOf(a) - order.indexOf(b) : a.localeCompare(b)).forEach(v => sel.add(new Option(v, v)));
    sel.value = cur;
  };
  set("#f-source", JOBS.map(j => j.source)); set("#f-mode", JOBS.map(j => j.mode)); set("#f-status", JOBS.map(j => j.status), STATUS);
}
const visibleJobs = () => JOBS.filter(j => j.score >= MIN_SCORE);
const stillOpen = j => j.hiring !== "closed";

// ------------------------------------------------------------------ dashboard
const SVG = (d, cls = "") => `<svg class="ic ${cls}" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const UP = SVG('<path d="M7 17 17 7"/><path d="M7 7h10v10"/>', "ai ai-up"), DOWN = SVG('<path d="m7 7 10 10"/><path d="M17 7v10H7"/>', "ai ai-down");
const isoDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayOf = v => { if (!v) return ""; const d = new Date(v.length <= 10 ? v + "T00:00:00" : v); return isNaN(d) ? "" : isoDay(d); };
function lastDays(n) { const out = [], t = new Date(); t.setHours(0, 0, 0, 0);
  for (let i = n - 1; i >= 0; i--) { const d = new Date(t); d.setDate(d.getDate() - i); out.push(d); } return out; }
function perDay(list, field, days) { const c = countBy(list.map(j => ({k: dayOf(j[field])})), "k"); return days.map(d => c.get(isoDay(d)) || 0); }
function spark(vals) {
  const W = 96, H = 40, max = Math.max(...vals), min = Math.min(...vals), flat = max === min;
  const pts = vals.map((v, i) => [i / (vals.length - 1) * (W - 4) + 2, flat ? H / 2 : H - 4 - (v - min) / (max - min) * (H - 8)]);
  const l = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" "), e = pts[pts.length - 1];
  return `<svg class="spark${flat ? " flat" : ""}" viewBox="0 0 ${W} ${H}" aria-hidden="true"><path class="a" d="${l} L${e[0]},${H} L2,${H} Z"/><path class="l" d="${l}"/><circle cx="${e[0]}" cy="${e[1]}" r="2.5"/></svg>`;
}
function delta(n, label) {
  const cls = n > 0 ? "up" : n < 0 ? "down" : "";
  return `<span class="delta ${cls}">${n > 0 ? UP : n < 0 ? DOWN : ""}${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n)}</span>${esc(label)}`;
}
function barcode(pct, quiet) { const n = 40, on = Math.round(Math.max(0, Math.min(100, pct)) / 100 * n);
  return `<div class="barcode${quiet ? " quiet" : ""}" aria-hidden="true">${Array.from({length: n}, (_, i) => `<i${i < on ? ' class="on"' : ""}></i>`).join("")}</div>`; }
function meters(el, rows, empty) {
  el.innerHTML = rows.length ? rows.map(r => `<div class="meter-row"><div class="top"><span>${esc(r.k)}</span><span><b>${r.v}</b>${r.of != null ? ` / ${r.of}` : ""}${r.unit ? " " + r.unit : ""}</span></div>${barcode(r.pct, r.quiet)}</div>`).join("")
    : `<div class="empty">${empty || "No data yet"}</div>`;
}
const initials = s => (String(s || "?").replace(/[^\p{L}\p{N} ]/gu, " ").trim().split(/\s+/).slice(0, 2).map(w => w[0]).join("") || "?").toUpperCase();
let ME = null, RANGE = 21;
async function loadMe() {
  try { ME = (await api("/api/autofill/profile")).values || {}; } catch { ME = {}; }
  const name = ME.full_name || [ME.first_name, ME.last_name].filter(Boolean).join(" ");
  if (name) { $("#me-name").textContent = name; $("#me-av").textContent = initials(name); }
  if (ME.email) $("#me-mail").textContent = ME.email;
  renderDashboard();
}

function renderDashboard() {
  const list = visibleJobs();
  const fresh24 = list.filter(j => j.is_new && stillOpen(j));
  const nb = $("#nav-new"); nb.hidden = !fresh24.length; nb.textContent = fresh24.length; nb.title = `${fresh24.length} new in the last 24 hours`;
  if (!$("#tab-dashboard").classList.contains("active")) return;

  const now = new Date(), h = now.getHours(), first = ME && (ME.first_name || (ME.full_name || "").split(" ")[0]);
  $("#hello").textContent = first ? `Good ${h < 12 ? "morning" : h < 17 ? "afternoon" : "evening"}, ${first}` : "Dashboard";
  $("#hello-sub").textContent = `${now.toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short", year: "numeric"})} · ${fresh24.length} new matches since yesterday`;

  // KPI strip: value, change against the previous period, 14-day trend
  const days14 = lastDays(14), week = isoDay(lastDays(7)[0]), since = (j, f) => dayOf(j[f]) >= week;
  const applied = list.filter(j => ["Applied","Interview","Offer","Rejected"].includes(j.status));
  const strong = list.filter(j => j.score >= 75);
  const y0 = Date.now() - 2 * 864e5, y1 = Date.now() - 864e5;
  const prev24 = list.filter(j => { const t = new Date(j.first_seen).getTime(); return t >= y0 && t < y1; }).length;
  let cum = list.filter(j => dayOf(j.first_seen) < isoDay(days14[0])).length;
  const kpis = [
    {k: "Matching jobs", v: list.length, s: perDay(list, "first_seen", days14).map(x => cum += x), d: delta(list.filter(j => since(j, "first_seen")).length, "this week")},
    {k: "New in last 24 h", v: fresh24.length, s: perDay(list, "first_seen", days14), d: delta(fresh24.length - prev24, "vs yesterday")},
    {k: "Strong matches (75+)", v: strong.length, s: perDay(strong, "first_seen", days14), d: delta(strong.filter(j => since(j, "first_seen")).length, "this week"), hl: true},
    {k: "Applied", v: applied.length, s: perDay(applied, "applied_on", days14), d: delta(applied.filter(j => since(j, "applied_on")).length, "this week")},
  ];
  $("#kpis").innerHTML = kpis.map(x => `<div class="kpi${x.hl ? " hl" : ""}"><div class="k">${x.k}</div><div class="v">${x.v.toLocaleString()}</div>${spark(x.s)}<div class="d">${x.d}</div></div>`).join("");

  // top matches
  const top = (fresh24.filter(j => j.status === "Not Applied").length ? fresh24 : list).filter(j => j.status === "Not Applied" && stillOpen(j)).sort((a, b) => b.score - a.score).slice(0, 8);
  $("#top-new").innerHTML = top.length ? `<ul class="toplist">${top.map(j => `
    <li data-id="${j.id}" tabindex="0" aria-label="${esc(j.title)} at ${esc(j.company)}, match ${j.score}">
      <span class="avatar" aria-hidden="true">${esc(initials(j.company))}</span>
      <div style="min-width:0"><div class="title">${esc(j.title)}</div><div class="co">${esc(j.company)} · ${esc(j.location)}</div></div>
      <span class="chip">${esc(j.source)}</span>
      <span class="score">${j.score}<span class="meter"><i style="width:${j.score}%"></i></span></span>
      <a class="apply" href="${esc(j.url)}" target="_blank" rel="noopener noreferrer" data-apply="${j.id}">Apply &#8599;</a></li>`).join("")}</ul>`
    : `<div class="empty">No jobs yet. Click <b>Search all now</b>.</div>`;
  $$("#top-new li").forEach(li => { li.onclick = e => { if (!e.target.closest("a")) openJob(+li.dataset.id); }; keyOpen(li); });
  bindApplyLinks($("#top-new"));

  // recently posted: all matches, strong share highlighted
  const days = lastDays(RANGE), inRange = list.filter(j => j.posted && j.posted >= isoDay(days[0]));
  const byDate = countBy(inRange, "posted"), strongBy = countBy(inRange.filter(j => j.score >= 70), "posted");
  $("#date-sum").innerHTML = `<div><div class="k"><i></i>Posted</div><div class="v">${inRange.length}</div></div>
    <div><div class="k"><i class="hi"></i>Strong (70+)</div><div class="v">${inRange.filter(j => j.score >= 70).length}</div></div>
    <div><div class="k">Open to Bangladesh</div><div class="v">${inRange.filter(j => j.eligible === "Yes").length}</div></div>`;
  vbar($("#c-date"), days.map(d => { const k = isoDay(d), v = byDate.get(k) || 0, p = strongBy.get(k) || 0,
      lbl = d.toLocaleDateString(undefined, {day: "numeric", month: "short"});
    return {k, v, part: p, label: lbl, tip: `${lbl}: <b>${v}</b> jobs posted, ${p} strong`}; }),
    {label: "Jobs by posting date", maxLabels: RANGE > 21 ? 10 : 11, h: 200, barW: 18, empty: "No jobs posted in this period"});

  // pipeline
  const st = countBy(list, "status"), inter = st.get("Interview") || 0, offers = st.get("Offer") || 0;
  $("#pipe-sub").textContent = `${inter} interview${inter === 1 ? "" : "s"} · ${offers} offer${offers === 1 ? "" : "s"} · ${list.length ? Math.round(applied.length / list.length * 100) : 0}% applied`;
  meters($("#c-status"), STATUS.map(k => ({k, v: st.get(k) || 0, of: list.length, pct: list.length ? (st.get(k) || 0) / list.length * 100 : 0, quiet: k === "Not Applied" || k === "Not Interested"})));

  // score bands and sources
  const bands = [[40,49],[50,59],[60,69],[70,79],[80,89],[90,100]].filter(([a]) => a + 9 >= MIN_SCORE);
  vbar($("#c-score"), bands.map(([a, b]) => { const v = list.filter(j => j.score >= a && j.score <= b).length;
    return {k: `${a}–${b}`, v, hi: a >= 70, tip: `Score ${a}–${b}: <b>${v}</b> jobs`}; }), {label: "Score bands", showVals: true, allLabels: true, h: 200, barW: 44});
  const src = [...countBy(list, "source")].sort((a, b) => b[1] - a[1]), smax = src.length ? src[0][1] : 1;
  meters($("#c-source"), src.slice(0, 8).map(([k, v]) => ({k, v, unit: v === 1 ? "job" : "jobs", pct: v / smax * 100})), "No jobs yet");
}
$$("#date-range button").forEach(b => b.onclick = () => {
  RANGE = +b.dataset.days; $$("#date-range button").forEach(x => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); }); renderDashboard(); });
$$("[data-goto]").forEach(b => b.onclick = () => showTab(b.dataset.goto));
// sidebar search jumps to the Jobs tab
$("#side-q").addEventListener("input", e => { if ($("#q").value !== e.target.value) { $("#q").value = e.target.value; $("#q").dispatchEvent(new Event("input")); }
  if (!$("#tab-jobs").classList.contains("active")) { showTab("jobs"); e.target.focus(); } });
$("#q").addEventListener("input", () => { $("#side-q").value = $("#q").value; });
addEventListener("keydown", e => { if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); $("#side-q").focus(); } });

// ------------------------------------------------------------------ jobs table
let sortKey = "score", sortDir = -1, limit = 100;
function filteredJobs() {
  const q = $("#q").value.trim().toLowerCase(), src = $("#f-source").value, el = $("#f-elig").value, mode = $("#f-mode").value,
        st = $("#f-status").value, ms = $("#f-score").value, min = ms === "cfg" ? MIN_SCORE : +ms, onlyNew = $("#f-new").checked,
        hide = $("#f-hide").checked, pd = +$("#f-posted").value, hf = $("#f-hiring").value;
  const since = pd ? isoDay(new Date(Date.now() - Math.abs(pd) * 864e5)) : "";
  return JOBS.filter(j => (!pd || (pd > 0 ? (j.posted || "") >= since : (j.posted || "") < since)) &&
    (!hf || (hf === "live" ? j.hiring !== "closed" : hf === "unknown" ? !j.hiring : j.hiring === hf)) && (!src || j.source === src) && (!el || j.eligible === el) && (!mode || j.mode === mode) &&
    (!st || j.status === st) && j.score >= min && (!onlyNew || j.is_new) &&
    (!hide || !["Applied","Interview","Offer","Rejected","Not Interested"].includes(j.status)) &&
    (!q || [j.title, j.company, j.location, j.why, j.notes, ...(j.matched || [])].join(" ").toLowerCase().includes(q)));
}
function ago(day) { // "today", "3 days ago" from a YYYY-MM-DD posting date
  if (!day) return "—";
  const d = Math.round((new Date(isoDay(new Date()) + "T00:00:00") - new Date(day.slice(0, 10) + "T00:00:00")) / 864e5);
  return d <= 0 ? "Today" : d === 1 ? "Yesterday" : d < 30 ? `${d} days ago` : d < 60 ? "1 month ago" : `${Math.floor(d / 30)} months ago`;
}
function hiringLine(j) { // only shown once we know; details (reason, when checked) in the tooltip
  if (j.hiring !== "closed" && j.hiring !== "open") return "";
  const tip = esc((j.hiring_note || "") + (j.checked_on ? " · checked " + fmtTime(j.checked_on) : ""));
  return `<div class="hire ${j.hiring}" title="${tip}">${j.hiring === "closed" ? "Not hiring" : "Hiring"}</div>`;
}
const eligHtml = e => {
  const c = {Yes: "var(--good)", Relocation: "var(--info)", No: "var(--crit)"}[e];
  return `<span class="d${c ? "" : " ring"}"${c ? ` style="background:${c}"` : ""}></span>${esc(e || "Check")}`;
};
function renderTable() {
  const list = filteredJobs();
  $("#count").textContent = `${list.length} of ${JOBS.length} jobs`;
  list.sort((a, b) => {
    const x = a[sortKey] ?? "", y = b[sortKey] ?? "";
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, {numeric: true});
    return c * sortDir || b.score - a.score;
  });
  $$("#tbl th[data-sort]").forEach(th => { th.classList.toggle("asc", th.dataset.sort === sortKey && sortDir === 1); th.classList.toggle("desc", th.dataset.sort === sortKey && sortDir === -1);
    th.setAttribute("aria-sort", th.dataset.sort !== sortKey ? "none" : sortDir === 1 ? "ascending" : "descending"); });
  $("#tbl tbody").innerHTML = list.slice(0, limit).map(j => `
    <tr data-id="${j.id}" tabindex="0"${j.hiring === "closed" ? ' class="is-closed"' : ""}>
      <td class="num"><span class="score">${j.score}<span class="meter"><i style="width:${j.score}%"></i></span></span></td>
      <td><div class="title">${esc(j.title)} ${j.hiring === "closed" ? '<span class="closed-tag">Closed</span>' : j.is_new ? '<span class="new-tag">New</span>' : ""}</div><div class="why">${esc(j.why)}</div></td>
      <td>${esc(j.company)}</td>
      <td>${esc(j.location)}<div class="why">${esc(j.mode)}</div></td>
      <td class="elig">${eligHtml(j.eligible)}</td>
      <td><span class="chip">${esc(j.source)}</span></td>
      <td class="num"><span title="${esc(j.posted)}">${ago(j.posted)}</span>${hiringLine(j)}</td>
      <td class="num">${j.exp_years != null ? j.exp_years + "+ yrs" : ""}</td>
      <td><select class="status-sel" data-id="${j.id}" aria-label="Status">${STATUS.map(s => `<option${s === j.status ? " selected" : ""}>${s}</option>`).join("")}</select></td>
      <td><a class="apply${j.hiring === "closed" ? " closed" : ""}" href="${esc(j.url)}" target="_blank" rel="noopener noreferrer" data-apply="${j.id}">${j.hiring === "closed" ? "View" : "Apply"} &#8599;</a></td>
    </tr>`).join("") || `<tr><td colspan="10" class="empty">No jobs match the filters</td></tr>`;
  $("#more").innerHTML = list.length > limit ? `<button class="btn" id="showmore" type="button">Show more (${list.length - limit} hidden)</button>` : "";
  if ($("#showmore")) $("#showmore").onclick = () => { limit += 100; renderTable(); };
  $$("#tbl tbody tr[data-id]").forEach(tr => { tr.onclick = e => { if (!e.target.closest("a,select")) openJob(+tr.dataset.id); }; keyOpen(tr); });
  $$("#tbl .status-sel").forEach(s => s.onchange = () => setStatus(+s.dataset.id, s.value));
  bindApplyLinks($("#tbl"));
}
$$("#tbl th[data-sort]").forEach(th => { th.tabIndex = 0; th.setAttribute("aria-sort", "none"); keyOpen(th); });
$$("#tbl th[data-sort]").forEach(th => th.onclick = () => {
  const k = th.dataset.sort;
  if (sortKey === k) sortDir = -sortDir; else { sortKey = k; sortDir = ["score","posted"].includes(k) ? -1 : 1; }
  renderTable();
});
let qT;
["#q","#f-source","#f-elig","#f-mode","#f-status","#f-posted","#f-hiring","#f-score","#f-new","#f-hide"].forEach(id =>
  $(id).addEventListener(id === "#q" ? "input" : "change", () => { clearTimeout(qT); qT = setTimeout(() => { limit = 100; renderTable(); }, id === "#q" ? 150 : 0); }));

async function setStatus(id, status) {
  try {
    const r = await api(`/api/jobs/${id}`, {method: "POST", body: {status}});
    const j = JOBS.find(x => x.id === id); if (j) { j.status = r.status; j.applied_on = r.applied_on; }
    toast(`Marked as ${status}`); renderDashboard();
  } catch (e) { toast(e.message); }
}
function bindApplyLinks(scope) {
  scope.querySelectorAll("a[data-apply]").forEach(a => a.addEventListener("click", () => {
    const id = +a.dataset.apply, j = JOBS.find(x => x.id === id);
    if (j && j.status === "Not Applied")
      setTimeout(() => toast(`Did you apply to ${j.title}?`, {label: "Mark as applied", fn: async () => { await setStatus(id, "Applied"); renderTable(); }}), 600);
  }));
}

// ------------------------------------------------------------------ job drawer
function md(text) { // minimal, safe markdown -> HTML for AI output
  const lines = esc(text).split("\n"); let html = "", list = null;
  const inline = s => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\*(.+?)\*/g, "<i>$1</i>").replace(/`(.+?)`/g, "<code>$1</code>");
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const l of lines) {
    let m;
    if ((m = l.match(/^#{1,4}\s+(.*)/))) { close(); html += `<h4>${inline(m[1])}</h4>`; }
    else if ((m = l.match(/^\s*[-*•]\s+(.*)/))) { if (list !== "ul") { close(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if (l.trim()) { close(); html += `<p>${inline(l)}</p>`; } else close();
  }
  close(); return html;
}
async function openJob(id) {
  const body = $("#drawer-body");
  body.innerHTML = `<div class="empty">Loading…</div>`;
  if (!$("#drawer").classList.contains("open")) lastFocus = document.activeElement;
  $("#drawer").classList.add("open"); $("#scrim").classList.add("open"); $("#drawer-close").focus();
  const j = await api(`/api/jobs/${id}`);
  body.innerHTML = `
    <h2 class="d-title" id="d-title">${esc(j.title)}</h2>
    <div class="meta">${esc(j.company)} · ${esc(j.location)} · ${esc(j.mode || "")} · ${esc(j.source)}${j.posted ? " · posted " + esc(j.posted) : ""}</div>
    <div><span class="score">Match ${j.score}<span class="meter"><i style="width:${j.score}%"></i></span></span>
      &nbsp; <span class="elig">${eligHtml(j.eligible)}</span>${j.exp_years != null ? ` &nbsp; <span class="chip">asks ${j.exp_years}+ yrs</span>` : ""}</div>
    <div class="acts">
      <a class="apply" href="${esc(j.url)}" target="_blank" rel="noopener noreferrer" data-apply="${j.id}">Open posting &amp; apply &#8599;</a>
      <label style="flex-direction:row;align-items:center;gap:6px">Status <select id="d-status">${STATUS.map(s => `<option${s === j.status ? " selected" : ""}>${s}</option>`).join("")}</select></label>
      ${j.applied_on ? `<span class="muted">applied ${esc(j.applied_on)}</span>` : ""}
    </div>
    <div class="hire-box" id="d-hire"></div>
    <div class="sub-h">Skills from the posting</div>
    <div class="chips">${j.matched.map(s => `<span class="chip have">${esc(s)}</span>`).join("")}${j.missing.map(s => `<span class="chip gap">${esc(s)}</span>`).join("")}
      ${!j.matched.length && !j.missing.length ? '<span class="muted">No description saved for this job.</span>' : ""}</div>
    <div class="hint">&#10003; = on your CV &nbsp; + = asked for in the posting, not on your CV</div>
    <div class="sub-h">How to tailor your application</div>
    <ul class="tips">${j.tips.map(t => `<li>${esc(t)}</li>`).join("")}</ul>
    <div class="sub-h">AI suggestions (Claude)</div>
    <div id="ai-area">${j.ai && j.ai.ok ? `<div class="ai-box">${md(j.ai.text)}</div><button class="btn small" id="ai-btn" data-refresh="1" type="button">Regenerate</button>`
      : `<div class="hint">Claude reads your CV and this posting, then rewrites your bullets, lists keywords and drafts a cover-letter opening. Your CV and the job text are sent to the Anthropic API.</div>
         <button class="btn" id="ai-btn" type="button">Get AI suggestions</button>`}</div>
    <div class="sub-h">Notes</div>
    <textarea id="d-notes" rows="3" placeholder="Contact person, referral, follow-up date…">${esc(j.notes || "")}</textarea>
    <div class="sub-h">Job description</div>
    <div class="desc">${j.description ? esc(j.description) : '<span class="muted">Not available. Open the posting to read it.</span>'}</div>`;
  $("#d-status").onchange = async e => { await setStatus(id, e.target.value); renderTable(); };
  $("#d-notes").onchange = async e => { await api(`/api/jobs/${id}`, {method: "POST", body: {notes: e.target.value}}); const x = JOBS.find(q => q.id === id); if (x) x.notes = e.target.value; toast("Notes saved"); };
  $("#ai-btn").onclick = async e => {
    const b = e.target; b.disabled = true; b.textContent = "Asking Claude… (up to a minute)";
    try {
      const r = await api(`/api/jobs/${id}/ai${b.dataset.refresh ? "?refresh=1" : ""}`, {method: "POST"});
      $("#ai-area").innerHTML = `<div class="ai-box">${md(r.text)}</div>`;
    } catch (err) { b.disabled = false; b.textContent = "Get AI suggestions"; toast(err.message); }
  };
  bindApplyLinks(body);
  renderHire(j);
}
function renderHire(j) { // "still hiring?" line in the job panel, with a re-check and manual override
  const box = $("#d-hire"); if (!box) return;
  const label = j.hiring === "closed" ? "No longer taking applications" : j.hiring === "open" ? "Still taking applications" : j.checked_on ? "Couldn't tell if it's still open" : "Not checked yet";
  box.className = "hire-box " + (j.hiring || "unknown");
  box.innerHTML = `<span class="hb-dot" aria-hidden="true"></span><div class="hb-text"><b>${label}</b>
      <span class="muted">${esc(j.hiring_note || "Posted " + ago(j.posted).toLowerCase())}${j.checked_on ? " · checked " + fmtTime(j.checked_on) : ""}</span></div>
    <button class="btn small" type="button" id="d-recheck">Check now</button>
    <button class="btn small ghost" type="button" id="d-mark">${j.hiring === "closed" ? "Mark as still hiring" : "Mark as closed"}</button>`;
  const apply = (r) => { Object.assign(j, r); const x = JOBS.find(y => y.id === j.id); if (x) Object.assign(x, {hiring: j.hiring, hiring_note: j.hiring_note, checked_on: j.checked_on});
    renderHire(j); renderTable(); renderDashboard(); };
  $("#d-recheck").onclick = async e => { e.target.disabled = true; e.target.textContent = "Checking…";
    try { const r = await api(`/api/jobs/${j.id}/check`, {method: "POST"}); apply(r);
      if (!r.result) toast(`Couldn't check: ${r.result_note}`); } catch (err) { toast(err.message); renderHire(j); } };
  $("#d-mark").onclick = async () => { const h = j.hiring === "closed" ? "open" : "closed";
    await api(`/api/jobs/${j.id}`, {method: "POST", body: {hiring: h}});
    apply({hiring: h, hiring_note: h === "closed" ? "you marked it as closed" : "you marked it as still hiring", checked_on: new Date().toISOString()});
    toast(h === "closed" ? "Marked as closed. It's hidden from your lists now." : "Marked as still hiring"); };
}
$("#check-now").onclick = async e => {
  e.target.disabled = true;
  try { const r = await api("/api/check", {method: "POST"}); toast(r.message); } catch (err) { toast(err.message); }
  e.target.disabled = false; pollState();
};
let lastFocus = null;
function closeDrawer() {
  if (!$("#drawer").classList.contains("open")) return;
  $("#drawer").classList.remove("open"); $("#scrim").classList.remove("open");
  if (lastFocus && document.contains(lastFocus)) lastFocus.focus(); lastFocus = null;
}
$("#drawer").addEventListener("keydown", e => { // keep Tab inside the open drawer
  if (e.key !== "Tab") return;
  const f = [...$("#drawer").querySelectorAll("a[href], button:not(:disabled), select, textarea, input, [tabindex='0']")].filter(x => x.offsetParent);
  if (!f.length) return;
  if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
  else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
});
$("#drawer-close").onclick = closeDrawer; $("#scrim").onclick = closeDrawer;
addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });

// ------------------------------------------------------------------ progress
const fmtTime = iso => { if (!iso) return "—"; const d = new Date(iso), diff = (d - new Date()) / 60000;
  if (Math.abs(diff) < 1) return "now";
  if (Math.abs(diff) < 60) return diff > 0 ? `in ${Math.round(diff)} min` : `${Math.round(-diff)} min ago`;
  if (Math.abs(diff) < 1440) return diff > 0 ? `in ${(diff / 60).toFixed(1)} h` : `${(-diff / 60).toFixed(1)} h ago`;
  return d.toLocaleString(undefined, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}); };
async function pollState() {
  let s;
  try { s = await api("/api/state"); } catch { setTimeout(pollState, 5000); return; }
  const pct = s.total ? Math.round(s.done / s.total * 100) : 0;
  $("#run-dot").className = "dot " + (s.running ? "run" : "idle");
  $("#run-pill").classList.toggle("running", s.running);
  $("#run-mini").style.transform = `scaleX(${pct / 100})`;
  $("#run-label").textContent = s.running
    ? (s.kind === "discover" ? `Searching the web ${s.done}/${s.total}` : `${s.current || "Starting"} (${s.done}/${s.total})`)
    : (s.last_finished ? `Idle · last search ${fmtTime(s.last_finished)}` : "Idle");
  $("#run-all").disabled = s.running; $("#disc-run").disabled = s.running;
  $("#sched-toggle").checked = s.scheduler_enabled;
  $("#prog-bar").style.transform = `scaleX(${s.running ? pct / 100 : 0})`;
  $("#prog-sub").textContent = s.running
    ? (s.kind === "discover" ? `Searching the web for job sites (${s.done}/${s.total} searches)` : `Searching ${s.total} source(s), started by ${s.trigger}. ${s.done} done.`)
    : (s.last_summary ? `Last run: ${s.last_summary}, ${fmtTime(s.last_finished)}` : "No search running");
  $("#prog-steps").innerHTML = s.steps.length ? s.steps.map(st => `
    <li class="st-${st.state === "running" ? "run" : st.state === "error" ? "err" : ""}"><span class="sd sd-${st.state}" role="img" aria-label="${st.state}"></span><span class="what">${esc(st.name)}</span>
      <span class="meta">${st.state === "done" ? `${st.count} fetched · ${st.added} new · ${st.secs}s` : st.state === "error" ? "failed" : st.state === "running" ? "running…" : "queued"}</span>
      ${st.state === "running" && s.detail ? `<span class="detail">${esc(s.detail)}</span>` : ""}${st.error ? `<span class="detail">${esc(st.error)}</span>` : ""}</li>`).join("")
    : `<li class="muted">${s.running ? esc(s.current || "") + (s.detail ? " · " + esc(s.detail) : "") : "Nothing running right now"}</li>`;
  $("#prog-next").innerHTML = s.next_runs.slice(0, 8).map(n => `<li><span>${esc(n.name)}</span><span>${s.scheduler_enabled ? fmtTime(n.next) : "paused"}</span></li>`).join("");
  const log = $("#prog-log"), atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 10;
  log.textContent = s.log.join("\n"); if (atBottom) log.scrollTop = log.scrollHeight;
  if (wasRunning && !s.running) { loadJobs(); if ($("#tab-sources").classList.contains("active")) loadSources(); if (s.kind === "discover" || $("#tab-discover").classList.contains("active")) loadSuggestions(); toast(s.last_summary || "Search finished"); }
  if (s.running && $("#tab-sources").classList.contains("active") && s.done !== pollState.lastDone) loadSources();
  const c = s.check || {};
  $("#check-now").disabled = !!c.running || s.running;
  $("#check-line").textContent = c.running ? `Checking which jobs are still hiring: ${c.done} of ${c.total}${c.current ? " · " + c.current : ""}`
    : c.last_finished ? `${c.last_summary} · ${fmtTime(c.last_finished)}. Sites that block checks are checked by the Chrome extension when you open them.` : "";
  if (pollState.checking && !c.running) { loadJobs(); if (c.closed) toast(c.last_summary); }
  pollState.checking = !!c.running;
  pollState.lastDone = s.done; wasRunning = s.running;
  setTimeout(pollState, s.running ? 1500 : 5000);
}
$("#run-all").onclick = async () => { try { await api("/api/run", {method: "POST", body: {}}); toast("Search started"); pollSoon(); } catch (e) { toast(e.message); } };
$("#sched-toggle").onchange = async e => { await api("/api/settings", {method: "POST", body: {scheduler_enabled: e.target.checked}}); toast(e.target.checked ? "Auto-search on" : "Auto-search paused"); };
function pollSoon() { wasRunning = true; }

// ------------------------------------------------------------------ sources
const INTERVALS = [[15,"15 min"],[30,"30 min"],[60,"1 hour"],[120,"2 hours"],[180,"3 hours"],[240,"4 hours"],[360,"6 hours"],[720,"12 hours"],[1440,"24 hours"]];
const KIND = {builtin: "Built-in", greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", workable: "Workable", smartrecruiters: "SmartRecruiters", rss: "RSS feed", jsonld: "Career page", links: "Web page", search: "Search page"};
async function loadSources() {
  SOURCES = await api("/api/sources");
  $("#src-tbl tbody").innerHTML = SOURCES.map(s => {
    const opts = INTERVALS.some(([v]) => v === s.interval_min) ? INTERVALS : [...INTERVALS, [s.interval_min, s.interval_min + " min"]];
    return `<tr data-id="${s.id}">
      <td><div class="title">${esc(s.name)}</div>${s.url ? `<a class="why" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a>` : ""}</td>
      <td>${KIND[s.kind] || s.kind}</td>
      <td><input type="checkbox" class="s-en" ${s.enabled ? "checked" : ""} aria-label="Enabled"></td>
      <td><select class="s-int">${opts.map(([v, l]) => `<option value="${v}"${v === s.interval_min ? " selected" : ""}>${l}</option>`).join("")}</select></td>
      <td class="num">${fmtTime(s.last_run)}</td>
      <td>${s.last_error ? `<div class="src-err" title="${esc(s.last_error)}">Failed: ${esc(s.last_error.slice(0, 90))}</div>` : s.last_count == null ? (s.last_run ? "imported from Excel" : "—") : `${s.last_count} fetched · ${s.last_added ?? 0} new`}</td>
      <td class="num">${s.enabled ? fmtTime(s.next_run) : "off"}</td>
      <td class="num">${s.total_jobs}</td>
      <td class="num"><button class="btn small s-run" type="button">Run now</button>${s.kind !== "builtin" ? ` <button class="btn small danger s-del" type="button">Remove</button>` : ""}</td></tr>`;
  }).join("");
  $$("#src-tbl tr[data-id]").forEach(tr => {
    const id = +tr.dataset.id;
    tr.querySelector(".s-en").onchange = e => api(`/api/sources/${id}`, {method: "PATCH", body: {enabled: e.target.checked}}).then(loadSources);
    tr.querySelector(".s-int").onchange = e => api(`/api/sources/${id}`, {method: "PATCH", body: {interval_min: +e.target.value}}).then(() => { toast("Schedule updated"); loadSources(); });
    tr.querySelector(".s-run").onclick = () => api("/api/run", {method: "POST", body: {source_ids: [id]}}).then(() => { toast("Search started"); pollSoon(); }).catch(e => toast(e.message));
    const del = tr.querySelector(".s-del");
    if (del) del.onclick = () => { if (confirm("Remove this website? Jobs already found stay in your list.")) api(`/api/sources/${id}`, {method: "DELETE"}).then(loadSources); };
  });
}
function testResultHtml(r) {
  return `<span class="${r.fit ? "ok" : "err"}">${KIND[r.kind] || r.kind}: found ${r.found} posting(s), ${r.fit} match your roles.</span>` +
    (r.sample.length ? `<div class="hint" style="margin-top:4px">e.g. ${r.sample.map(esc).join(" · ")}</div>` : "") +
    (!r.found ? `<div class="hint">Nothing could be read. The site may need JavaScript or block bots. If it has a search box, try a search URL with {q}.</div>` : "");
}
$("#src-test").onclick = async () => {
  const out = $("#src-result"); out.innerHTML = "Testing… (can take up to 30 s)";
  try { out.innerHTML = testResultHtml(await api("/api/sources/test", {method: "POST", body: {url: $("#src-url").value}})); }
  catch (e) { out.innerHTML = `<span class="err">${esc(e.message)}</span>`; }
};
$("#src-add").onclick = async () => {
  const out = $("#src-result"); out.innerHTML = "Connecting…";
  try {
    await api("/api/sources", {method: "POST", body: {url: $("#src-url").value, interval_min: +$("#src-int").value}});
    out.innerHTML = `<span class="ok">Connected. A first search is running now, and you can follow it on the Dashboard.</span>`;
    $("#src-url").value = ""; loadSources(); pollSoon();
  } catch (e) { out.innerHTML = `<span class="err">${esc(e.message)}</span>`; }
};

// ------------------------------------------------------------------ discover
async function loadSuggestions() {
  const d = await api("/api/suggestions");
  $("#disc-sub").textContent = "Searches the web (DuckDuckGo) with your search terms for job boards and for companies hiring for your roles, then suggests websites to connect. " +
    (d.last_discover ? `Last searched ${fmtTime(d.last_discover)}.` : "Not searched yet.");
  const ev = $("#disc-every"); if (![...ev.options].some(o => +o.value === d.every_hours)) ev.add(new Option(`${d.every_hours} hours`, d.every_hours)); ev.value = String(d.every_hours);
  const card = s => `<div class="scard" data-id="${s.id}">
      <div class="t">${esc(s.title || s.domain)}</div>
      <a class="u" href="${esc(s.url.replace("{q}", "product"))}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a>
      <div class="s">${esc(s.snippet)}</div>
      <div class="hint" style="margin:0">Found by: “${esc(s.query)}”${s.hits > 1 ? ` · seen ${s.hits}×` : ""}</div>
      <div class="acts"><button class="btn small sg-test" type="button">Test</button><button class="btn small primary sg-add" type="button">Connect</button>
        <button class="btn small ghost sg-dis" type="button">Dismiss</button></div><div class="res"></div></div>`;
  for (const kind of ["company", "board"]) {
    const items = d.items.filter(s => s.kind === kind);
    $(`#n-${kind}`).textContent = items.length ? `(${items.length})` : "";
    $(`#sugg-${kind}`).innerHTML = items.map(card).join("") || `<div class="empty">No suggestions yet. Click <b>Search the web now</b>.</div>`;
  }
  $$(".scard").forEach(c => {
    const id = +c.dataset.id, s = d.items.find(x => x.id === id), res = c.querySelector(".res");
    c.querySelector(".sg-test").onclick = async () => { res.textContent = "Testing…";
      try { res.innerHTML = testResultHtml(await api("/api/sources/test", {method: "POST", body: {url: s.url}})); } catch (e) { res.innerHTML = `<span class="err">${esc(e.message)}</span>`; } };
    c.querySelector(".sg-add").onclick = async () => { res.textContent = "Connecting…";
      try { await api("/api/sources", {method: "POST", body: {url: s.url, suggestion_id: id, interval_min: 360}}); toast("Connected. The first search is running."); pollSoon(); loadSuggestions(); }
      catch (e) { res.innerHTML = `<span class="err">${esc(e.message)}</span>`; } };
    c.querySelector(".sg-dis").onclick = async () => { await api(`/api/suggestions/${id}/dismiss`, {method: "POST"}); c.remove(); };
  });
}
$("#disc-run").onclick = async () => { try { await api("/api/discover", {method: "POST"}); toast("Web search started. Follow it on the Dashboard."); pollSoon(); } catch (e) { toast(e.message); } };
$("#disc-every").onchange = async e => { await api("/api/settings", {method: "POST", body: {discover_every_hours: +e.target.value}}); toast("Saved"); };

// ------------------------------------------------------------------ profile / CV
let PROFILE = null;
async function loadProfile() {
  PROFILE = await api("/api/profile");
  const p = PROFILE, s = p.settings;
  $("#cv-sub").textContent = p.cv_file ? `Using ${p.cv_file} (uploaded ${fmtTime(p.cv_uploaded)})` : "No CV uploaded yet";
  $("#n-skills").textContent = `(${p.skills.length})`;
  $("#my-skills").innerHTML = p.skills.map(k => `<span class="chip">${esc(k)}<button class="x" data-k="${esc(k)}" type="button" aria-label="Remove ${esc(k)}">&times;</button></span>`).join("");
  $("#skill-list").innerHTML = p.all_skills.filter(k => !p.skills.includes(k)).map(k => `<option value="${esc(k)}">`).join("");
  $$("#my-skills .x").forEach(b => b.onclick = () => saveSkills([], [b.dataset.k]));
  $("#s-terms").value = s.search_terms.join("\n");
  $("#s-exp").value = s.experience_years; $("#s-min").value = s.min_score; $("#s-days").value = Math.round(s.hours_old / 24);
  $("#s-res").value = s.results_per_search; $("#s-drop").checked = s.drop_remote_jobs_not_open_to_bangladesh;
  $("#s-excl").value = s.title_exclude_keywords.join(", ");
  $("#disc-every").value = String(s.discover_every_hours);
  loadInsights(); loadAppProfile();
}
async function loadAppProfile() {
  const d = await api("/api/autofill/profile");
  $("#ap-photo-img").hidden = !d.photo; $("#ap-photo-none").hidden = !!d.photo;
  if (d.photo) $("#ap-photo-img").src = `/api/photo/file?t=${encodeURIComponent(d.photo.uploaded)}`;
  $("#ap-form").innerHTML = d.fields.map(f => {
    if (f.kind === "section") return `<h3 class="ap-sec">${esc(f.label)}</h3>`;
    const v = d.values[f.key] || "", id = `ap-${f.key}`;
    const tag = d.from_cv.includes(f.key) && !d.saved.includes(f.key) ? '<span class="chip">from CV</span>' : "";
    if (f.kind === "long") return `<label class="wide" for="${id}"><span>${esc(f.label)}${tag}</span><textarea id="${id}" data-k="${f.key}" rows="3">${esc(v)}</textarea></label>`;
    if (f.kind.startsWith("choice:")) {
      const opts = ["", ...f.kind.slice(7).split("|")];
      return `<label for="${id}">${esc(f.label)}<select id="${id}" data-k="${f.key}">${opts.map(o => `<option value="${esc(o)}"${o === v ? " selected" : ""}>${o || "Ask me each time"}</option>`).join("")}</select></label>`;
    }
    return `<label for="${id}"><span>${esc(f.label)}${tag}</span><input id="${id}" data-k="${f.key}" value="${esc(v)}"></label>`;
  }).join("");
}
$("#ap-photo-in").onchange = async e => {
  const file = e.target.files[0]; if (!file) return;
  const fd = new FormData(); fd.append("file", file); e.target.value = "";
  $("#ap-photo-msg").textContent = "Uploading…";
  try { await api("/api/photo", {method: "POST", body: fd}); $("#ap-photo-msg").textContent = "Photo saved."; loadAppProfile(); }
  catch (err) { $("#ap-photo-msg").textContent = err.message; }
};
$("#ap-save").onclick = async () => {
  const values = {}; $$("#ap-form [data-k]").forEach(el => values[el.dataset.k] = el.value);
  try { await api("/api/autofill/profile", {method: "POST", body: {values}}); $("#ap-msg").textContent = "Saved. The extension picks it up next time you open it."; loadAppProfile(); }
  catch (e) { $("#ap-msg").textContent = e.message; }
};
async function saveSkills(add, remove) {
  const p = PROFILE;
  let extra = new Set(p.extra_skills), removed = new Set(p.removed_skills);
  add.forEach(k => { extra.add(k); removed.delete(k); });
  remove.forEach(k => { extra.delete(k); if (p.detected_skills.includes(k)) removed.add(k); });
  const r = await api("/api/skills", {method: "POST", body: {extra: [...extra], removed: [...removed]}});
  toast(`Skills saved. ${r.rescored} jobs re-scored.`); await loadProfile(); loadJobs();
}
$("#skill-add-btn").onclick = () => { const v = $("#skill-add").value.trim(); if (v) { $("#skill-add").value = ""; saveSkills([v], []); } };
$("#skill-add").onkeydown = e => { if (e.key === "Enter") $("#skill-add-btn").click(); };
$("#s-save").onclick = async () => {
  $("#s-msg").textContent = "Saving…";
  try {
    const r = await api("/api/settings", {method: "POST", body: {
      search_terms: $("#s-terms").value.split("\n"), experience_years: +$("#s-exp").value, min_score: +$("#s-min").value,
      hours_old: Math.max(1, +$("#s-days").value) * 24, results_per_search: +$("#s-res").value,
      drop_remote_jobs_not_open_to_bangladesh: $("#s-drop").checked, title_exclude_keywords: $("#s-excl").value.split(",")}});
    $("#s-msg").textContent = `Saved. ${r.rescored} jobs re-scored.`; loadJobs(); loadInsights();
  } catch (e) { $("#s-msg").textContent = e.message; }
};
async function uploadCv(file) {
  const fd = new FormData(); fd.append("file", file);
  $("#cv-sub").textContent = "Uploading and re-scoring…";
  try { const r = await api("/api/cv", {method: "POST", body: fd}); toast(`CV updated. ${r.rescored} jobs re-scored.`); await loadProfile(); loadJobs(); }
  catch (e) { toast(e.message); loadProfile(); }
}
$("#cv-file").onchange = e => e.target.files[0] && uploadCv(e.target.files[0]);
const drop = $("#drop");
["dragenter","dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave","drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => e.dataTransfer.files[0] && uploadCv(e.dataTransfer.files[0]));

async function loadInsights() {
  const d = await api("/api/insights");
  $("#ins-sub").textContent = `Based on ${d.jobs_with_description} matching job descriptions.`;
  $("#ins-tips").innerHTML = d.tips.map(t => `<li>${esc(t)}</li>`).join("");
  const toItems = arr => arr.slice(0, 10).map(x => ({k: x.skill, v: x.pct, tip: `${esc(x.skill)}: <b>${x.pct}%</b> of jobs (${x.jobs})`}));
  hbar($("#c-missing"), toItems(d.missing), {label: "Missing skills", max: 100, fmt: v => v + "%", empty: "Not enough job descriptions yet"});
  hbar($("#c-strong"), toItems(d.strong), {label: "Strong skills", max: 100, fmt: v => v + "%", empty: "Not enough job descriptions yet"});
}

// ------------------------------------------------------------------ boot
let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { renderDashboard(); if ($("#tab-cv").classList.contains("active")) loadInsights(); }, 200); });
loadJobs().then(() => { const h = location.hash.slice(1); if (["jobs","sources","discover","cv"].includes(h)) showTab(h); });
pollState(); loadMe();
