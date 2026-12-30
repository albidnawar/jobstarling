const PORTAL = "http://127.0.0.1:8765";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"}[c]));
// Messages to the background worker, with a time limit: if it doesn't answer, the popup says so instead of hanging.
function send(msg, ms = 15000) {
  return Promise.race([chrome.runtime.sendMessage(msg),
    new Promise((_, no) => setTimeout(() => no(new Error("The extension's background worker didn't answer.")), msg.type === "cover" ? 200000 : ms))]);
}
// Used when the background worker is stuck: ask the portal directly from the popup.
async function directStatus(why) {
  try {
    const r = await fetch(PORTAL + "/api/autofill/profile", {signal: AbortSignal.timeout(8000)});
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const d = await r.json();
    return {connected: true, profile: d.values, cv: d.cv_file ? {name: d.cv_file} : null, photo: d.photo, workerProblem: why};
  } catch (e) {
    const s = await chrome.storage.local.get(["profile", "cv", "photo"]);
    return {connected: false, error: `${why} The portal also didn't answer (${e.message}).`, workerProblem: why,
            profile: s.profile || null, cv: s.cv ? {name: s.cv.name} : null, photo: s.photo ? {name: s.photo.name} : null};
  }
}
function diagnose(s) {
  if (s.workerProblem) return `<div class="warn"><b>The extension needs a reload.</b> Open <code>chrome://extensions</code> and click the ↻ reload icon on Job Finder Autofill, then reopen this popup.</div>`;
  if (s.connected) return "";
  if (s.permission === false) return `<div class="warn"><b>Chrome is blocking access to the portal.</b></div><button class="btn small" id="grant" type="button">Allow access to Job Finder</button>`;
  return `<div class="warn"><b>${esc(s.error || "Can't reach the Job Finder portal.")}</b></div>
    <ol class="muted fix"><li>Make sure the portal window is open. If not, double-click <code>start_portal.bat</code> in the Job Finder folder.</li>
    <li>Check that <a href="${PORTAL}" target="_blank">${PORTAL}</a> opens in a tab.</li>
    <li>Then press Retry.</li></ol>`;
}
let tab = null, connected = false;

async function inject() {
  try { await chrome.scripting.executeScript({target: {tabId: tab.id, allFrames: true}, files: ["autofill.js"]}); }
  catch { await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ["autofill.js"]}); }
}
async function inFrames(func, args) {
  let res;
  try { res = await chrome.scripting.executeScript({target: {tabId: tab.id, allFrames: true}, func, args}); }
  catch { res = await chrome.scripting.executeScript({target: {tabId: tab.id}, func, args}); }
  return res.map(r => r.result).filter(Boolean);
}
async function pageInfo() {
  await inject();
  const [r] = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: () => window.__jfPageInfo && window.__jfPageInfo()});
  return r && r.result;
}
function restricted() {
  return !tab || !/^https?:/.test(tab.url || "") || /chrome\.google\.com\/webstore|chromewebstore\.google\.com/.test(tab.url);
}
function show(html) { $("#result").innerHTML = html; }

async function init() {
  [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  let s;
  try { s = await send({type: "status"}); if (!s) throw new Error("The extension's background worker gave no answer."); }
  catch (e) { s = await directStatus(e.message); }
  connected = !!s.connected && !s.workerProblem;
  $("#dot").className = "dot " + (connected ? "on" : s.profile ? "off" : "none");
  $("#status").textContent = connected ? "Connected to Job Finder" : s.workerProblem ? "Extension needs a reload"
    : s.profile ? "Portal not reachable: using saved profile" : "Can't reach Job Finder";
  const help = diagnose(s);
  $("#diag").hidden = !help; $("#diag").innerHTML = help;
  if (help && !s.workerProblem) $("#diag").insertAdjacentHTML("beforeend", `<button class="btn small" id="retry" type="button">Retry</button>`);
  if ($("#retry")) $("#retry").onclick = () => { $("#status").textContent = "Connecting…"; init(); };
  if ($("#grant")) $("#grant").onclick = async () => { if (await chrome.permissions.request({origins: [PORTAL + "/*"]})) init(); };
  if (s.profile) {
    const p = s.profile;
    $("#p-name").textContent = p.full_name || `${p.first_name || ""} ${p.last_name || ""}`.trim() || "Your profile";
    $("#p-meta").textContent = [p.headline, p.email, p.phone].filter(Boolean).join(" · ");
    $("#p-cv").textContent = (s.cv ? `CV: ${s.cv.name}` : "No CV file: upload one in Job Finder → My CV") + (s.photo ? " · photo ready" : " · no photo");
  } else {
    $("#p-name").textContent = "No profile yet";
    $("#p-meta").textContent = "Double-click start_portal.bat in the Job Finder folder, then reopen this popup.";
    $("#fill").disabled = true;
  }
  if (restricted()) { $("#fill").disabled = $("#cover").disabled = $("#applied").disabled = true; show(`<span class="muted">Open a job application page to use autofill.</span>`); return; }
  if (connected) {
    const r = await send({type: "lookup", url: tab.url});
    if (r && r.job) {
      const j = r.job;
      $("#match").hidden = false;
      $("#match").innerHTML = `In your Job Finder list: <b>${esc(j.title)}</b> at ${esc(j.company)}<br>Match score <b>${j.score}</b> · Status <b>${esc(j.status)}</b>${j.applied_on ? ` (applied ${esc(j.applied_on)})` : ""}`;
    }
  }
}

$("#fill").onclick = async () => {
  const b = $("#fill"); b.disabled = true; b.textContent = "Filling…";
  try {
    const data = await send({type: "getFillData", url: tab.url});
    if (!data || !data.profile) throw new Error(data && data.error ? data.error : "No profile yet. Start the Job Finder portal first.");
    await inject();
    const results = await inFrames(opts => window.__jfFill ? window.__jfFill(opts) : null, [{...data, overwrite: $("#overwrite").checked}]);
    const filled = results.flatMap(r => r.filled), review = [...new Set(results.flatMap(r => r.review))];
    const total = results.reduce((n, r) => n + r.fields, 0);
    if (!total) { show(`<span class="warn">No form fields found on this page.</span><div class="muted">Click the site's “Apply” button first, then autofill the form that opens.</div>`); return; }
    show(`<div class="ok">Filled ${filled.length} field(s).</div>` +
      (review.length ? `<h4 class="warn">Check these yourself (${review.length})</h4><ul>${review.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "") +
      `<div class="muted" style="margin-top:6px">Review everything, then submit. Afterwards click “Mark as applied”.</div>`);
  } catch (e) { show(`<span class="err">${esc(e.message)}</span>`); }
  finally { b.disabled = false; b.textContent = "Autofill this page"; }
};

$("#cover").onclick = async () => {
  const b = $("#cover"); b.disabled = true; b.textContent = "Writing…";
  try {
    const info = await pageInfo();
    const r = await send({type: "cover", page: {...(info || {url: tab.url, title: tab.title}), ai: true}});
    if (r.error) throw new Error(r.offline ? "The Job Finder portal isn't running. Start it to write cover letters." : r.error);
    if (!r.ok) throw new Error(r.text);
    $("#cover-box").hidden = false;
    $("#cover-text").value = r.text;
    $("#cover-note").textContent = r.ai ? "Written by Claude for this job. Edit it before using it."
      : "Template letter. Set up the Anthropic API (see the portal README) for a letter tailored to each job.";
  } catch (e) { show(`<span class="err">${esc(e.message)}</span>`); }
  finally { b.disabled = false; b.textContent = "Write cover letter"; }
};
$("#cover-fill").onclick = async () => {
  const text = $("#cover-text").value;
  await send({type: "saveCover", url: tab.url, text});
  const data = await send({type: "getFillData", url: tab.url});
  await inject();
  const results = await inFrames(opts => window.__jfFill ? window.__jfFill(opts) : null, [{profile: data.profile, cv: null, photo: null, coverLetter: text, overwrite: false}]);
  const n = results.flatMap(r => r.filled).length;
  show(n ? `<span class="ok">Cover letter added to the form.</span>` : `<span class="warn">No cover-letter text box found. Use Copy and paste it, or upload it as a file.</span>`);
};
$("#cover-copy").onclick = async () => { await navigator.clipboard.writeText($("#cover-text").value); $("#cover-note").textContent = "Copied to clipboard."; };

$("#applied").onclick = async () => {
  const b = $("#applied"); b.disabled = true;
  try {
    const info = await pageInfo();
    const r = await send({type: "applied", page: info || {url: tab.url, title: tab.title}});
    if (r.error) throw new Error(r.offline ? "The Job Finder portal isn't running, so this couldn't be saved." : r.error);
    show(`<span class="ok">${r.added ? "Added to Job Finder" : "Updated in Job Finder"} with status Applied.</span>`);
    init();
  } catch (e) { show(`<span class="err">${esc(e.message)}</span>`); }
  finally { b.disabled = false; }
};
$("#edit").onclick = e => { e.preventDefault(); chrome.tabs.create({url: PORTAL + "/#cv"}); };

init();
