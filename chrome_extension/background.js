// Talks to the Job Finder portal on this computer and keeps a copy of your profile and CV,
// so autofill keeps working while the portal is closed.
const PORTALS = ["http://127.0.0.1:8765", "http://localhost:8765"];
let base = PORTALS[0];

// Calls the portal, trying 127.0.0.1 then localhost, and gives up after `timeout` ms instead of hanging.
async function portal(path, opts = {}) {
  const {timeout = 8000, ...o} = opts;
  if (o.body) { o.body = JSON.stringify(o.body); o.headers = {"Content-Type": "application/json"}; }
  let last;
  for (const b of [base, ...PORTALS.filter(x => x !== base)]) {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), timeout);
    let r;
    try { r = await fetch(b + path, {...o, signal: ctl.signal}); }
    catch (e) { last = e; continue; }
    finally { clearTimeout(t); }
    base = b;
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `The portal answered HTTP ${r.status}`);
    return r;
  }
  throw new Error(last && last.name === "AbortError" ? "The Job Finder portal didn't answer in time."
    : "Can't reach the Job Finder portal at 127.0.0.1:8765. Is its window open?");
}

function toBase64(buf) {
  const bytes = new Uint8Array(buf); let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function refresh() {
  const prof = await (await portal("/api/autofill/profile")).json();
  const store = {profile: prof.values, profileAt: new Date().toISOString(), cvName: prof.cv_file};
  try {
    const r = await portal("/api/cv/file");
    store.cv = {name: prof.cv_file || "CV.pdf", type: r.headers.get("content-type") || "application/pdf", base64: toBase64(await r.arrayBuffer())};
  } catch { /* no CV uploaded yet */ }
  try {
    if (!prof.photo) throw 0;
    const r = await portal("/api/photo/file");
    store.photo = {name: prof.photo.name, type: "image/jpeg", base64: toBase64(await r.arrayBuffer())};
  } catch { store.photo = null; /* no photo uploaded */ }
  await chrome.storage.local.set(store);
  return store;
}

async function status() {
  const brief = s => ({profile: s.profile || null, profileAt: s.profileAt, cv: s.cv ? {name: s.cv.name} : null, photo: s.photo ? {name: s.photo.name} : null});
  try { return {connected: true, ...brief(await refresh())}; }
  catch (e) {
    const permission = await chrome.permissions.contains({origins: ["http://127.0.0.1:8765/*"]});
    return {connected: false, error: e.message, permission, ...brief(await chrome.storage.local.get(["profile", "profileAt", "cv", "photo"]))};
  }
}

async function fillData(tabUrl) {
  let s = await chrome.storage.local.get(["profile", "cv", "photo", "cover"]);
  if (!s.profile) { try { s = {...s, ...(await refresh())}; } catch (e) { return {error: e.message}; } }
  const cover = s.cover && tabUrl && s.cover.url === tabUrl ? s.cover.text : "";
  return {profile: s.profile, cv: s.cv || null, photo: s.photo || null, coverLetter: cover};
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    try {
      switch (msg.type) {
        case "status": return reply(await status());
        case "getFillData": return reply(await fillData(msg.url || sender.tab?.url));
        case "lookup": return reply(await (await portal("/api/autofill/lookup?url=" + encodeURIComponent(msg.url))).json());
        case "cover": {
          const r = await (await portal("/api/autofill/cover", {method: "POST", body: msg.page, timeout: 180000})).json();
          if (r.ok) await chrome.storage.local.set({cover: {url: msg.page.url, text: r.text}});
          return reply(r);
        }
        case "saveCover": await chrome.storage.local.set({cover: {url: msg.url, text: msg.text}}); return reply({ok: true});
        case "applied": return reply(await (await portal("/api/autofill/applied", {method: "POST", body: msg.page})).json());
        case "hiring": return reply(await (await portal("/api/autofill/hiring", {method: "POST", body: {url: msg.url, state: msg.state, note: msg.note}})).json());
        default: return reply({error: "unknown message"});
      }
    } catch (e) { reply({error: e.message, offline: true}); }
  })();
  return true; // keep the channel open for the async reply
});
