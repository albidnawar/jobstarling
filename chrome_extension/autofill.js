// Job Finder Autofill - fills job application forms from your Job Finder profile.
// Runs inside the page. It never submits a form: you review and press Submit yourself.
(() => {
  if (window.__jfAutofill) return;
  window.__jfAutofill = true;

  // ----------------------------------------------------------------- field rules (most specific first)
  // key: profile field, or a special action. rx: tested against the field's label/name/placeholder text.
  const SKIP = /gender|\bsex\b|race|ethnic|veteran|disab|sexual|orientation|hispanic|latino|religion|ধর্ম|লিঙ্গ|blood group|social security|\bssn\b|passport|captcha|password|search|in bangla|bangla ?(name|version)|বাংলায়|signature/;
  // relatives' details that are not names (phone, occupation, NID…) must not get the parent's name
  const NOT_NAME = /phone|mobile|cell|contact|occupation|profession|nid|national|income|email|address|\bage\b|পেশা|মোবাইল|ঠিকানা/;
  const RULES = [
    {key: "sponsorship", rx: /sponsor|visa/},
    {key: "work_auth", rx: /authori[sz]ed to work|work authori[sz]ation|right to work|legally (able|eligible|permitted)|eligible to work/},
    {key: "relocate", rx: /relocat/},
    {key: "remote_ok", rx: /\bremote(ly)?\b.*\b(work|comfortable|open|okay|ok)\b|\bwork(ing)? remote/},
    {key: "email", rx: /e-?mail|ই-?মেইল/},
    {key: "father_name", rx: /father|পিতা|বাবা/, not: NOT_NAME},
    {key: "mother_name", rx: /mother|মাতা|মায়ের/, not: NOT_NAME},
    {key: "dob", rx: /date of birth|birth ?(date|day)|\bdob\b|d\.o\.b|born on|জন্ম ?তারিখ/},
    {key: "nid", rx: /national ?id|national identi|(^|[^a-z])nid([^a-z]|no|num|$)|n\.i\.d|voter id|জাতীয় পরিচয়|এনআইডি/},
    {key: "marital_status", rx: /marital|married|বৈবাহিক/},
    {key: "__adult", rx: /(at least|over|above|older than) (the age of )?18|18 years (of age|or older)|of legal (working )?age/},
    {key: "age", rx: /^age\b|\bage\b|বয়স/, not: /agency|range|wage|page|stage/},
    {key: "linkedin", rx: /linked\s?in/},
    {key: "github", rx: /git\s?hub/},
    {key: "portfolio", rx: /portfolio|personal (web)?site|website|\bblog\b|other (link|url)|\burl\b/},
    {key: "phone", rx: /phone|mobile|cell|telephone|contact (no|number)|whats\s?app/},
    {key: "first_name", rx: /first.?name|given.?name|\bfname\b|forename|preferred (first )?name/},
    {key: "last_name", rx: /last.?name|surname|family.?name|\blname\b/},
    {key: "full_name", rx: /full.?name|legal name|your name|candidate'?s? name|applicant'?s? name|name of (the )?(applicant|candidate)|^name\b|\bname\s*\*?$|^নাম|প্রার্থীর নাম|আবেদনকারীর নাম/,
     not: /company|school|university|institut|employer|reference|referr|manager|emergency|middle|user ?name|file|nick|father|mother|spouse|husband|wife|guardian|nominee|bank|account|project|course|degree|exam|board/},
    {key: "permanent_address", rx: /permanent (home )?addr|স্থায়ী ঠিকানা/, not: /e-?mail|line ?2|address ?2/},
    {key: "address", rx: /present addr|current addr|mailing addr|residential addr|home addr|contact addr|street|address line ?1?\b|^address|\baddress\b|বর্তমান ঠিকানা|ঠিকানা/,
     not: /e-?mail|\bip\b|web|line ?2|address ?2|city.*country/},
    {key: "city", rx: /\bcity\b|\btown\b|district|division|জেলা|বিভাগ/},
    {key: "nationality", rx: /nationality|citizenship|জাতীয়তা/},
    {key: "country", rx: /\bcountry\b|^দেশ/, not: /phone|code/},
    {key: "location", rx: /location|where are you (based|located)|based in|current residence|city.*country/, not: /email|relocat|willing/},
    {key: "current_company", rx: /current (company|employer)|present (company|employer)|company name|\bemployer\b|organi[sz]ation/},
    {key: "headline", rx: /current (job )?(title|role|position|designation)|job title|\bheadline\b|designation/},
    {key: "years_experience", rx: /years of (relevant |professional |total |work )?experience|how many years|total experience|experience \(years\)|\byoe\b/},
    {key: "qualification", rx: /educational qualification|highest (level of )?(education|qualification|degree)|last (academic )?(degree|qualification)|education(al)? level|level of education|শিক্ষাগত যোগ্যতা/},
    {key: "school", rx: /school|university|college|institut|শিক্ষা ?প্রতিষ্ঠান|প্রতিষ্ঠানের নাম|বিশ্ববিদ্যালয়/},
    {key: "degree", rx: /\bdegree\b|qualification|exam(ination)? (name|title)|ডিগ্রি/},
    {key: "discipline", rx: /discipline|major|field of study|\bsubject\b/},
    {key: "gpa", rx: /\bc?gpa\b|grade point|\bcgpa\b|\bresult\b|ফলাফল/},
    {key: "grad_year", rx: /graduation (year|date)|year of graduation|graduat(ed|ing) (in|year)|passing year/},
    {key: "salary", rx: /salary|compensation|pay expectation|\bctc\b|expected (pay|rate)|desired pay/},
    {key: "notice", rx: /notice period|start date|available to start|availability|when can you (start|join)|earliest|joining/},
    {key: "timezone", rx: /time ?zone/},
    {key: "pronouns", rx: /pronoun/},
    {key: "hear", rx: /how did you (hear|find|learn)|hear about|where did you (see|find)|referral source|\bsource\b/},
    {key: "__cover", rx: /cover.?letter|letter of (motivation|interest)|motivation letter/},
    {key: "skills", rx: /\bskills?\b|technolog|tools you/},
    {key: "summary", rx: /about (yourself|you)|summary|introduce yourself|\bbio\b|tell us about|professional profile|describe yourself/},
  ];

  // ----------------------------------------------------------------- helpers
  const norm = s => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
  const visible = el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return (r.width > 0 || r.height > 0) && cs.visibility !== "hidden" && cs.display !== "none"; };
  const textOf = id => { const n = id && document.getElementById(id); return n ? n.innerText || n.textContent : ""; };

  function labelText(el) {
    const parts = [];
    if (el.id) document.querySelectorAll(`label[for="${CSS.escape(el.id)}"]`).forEach(l => parts.push(l.innerText));
    const wrap = el.closest("label"); if (wrap) parts.push(wrap.innerText);
    (el.getAttribute("aria-labelledby") || "").split(/\s+/).forEach(id => parts.push(textOf(id)));
    parts.push(el.getAttribute("aria-label"));
    if (!parts.join("").trim()) { // question text in the surrounding block (fieldset legend, field wrapper)
      const fs = el.closest("fieldset"); const lg = fs && fs.querySelector("legend"); if (lg) parts.push(lg.innerText);
      let p = el.parentElement;
      for (let i = 0; p && i < 4 && !parts.join("").trim(); i++, p = p.parentElement) {
        const l = p.querySelector("label, legend, [class*='label'], [class*='question']");
        if (l && !l.contains(el) && (l.innerText || "").length < 250) parts.push(l.innerText);
      }
    }
    return parts.filter(Boolean).join(" ");
  }
  function describe(el) {
    return norm([labelText(el), el.placeholder, el.name, el.id, el.getAttribute("autocomplete"),
                 el.getAttribute("data-automation-id"), el.getAttribute("data-qa")].filter(Boolean).join(" | "));
  }
  // questions about someone else: only the parents' names are filled, never your own phone, email, NID…
  const OTHER_PERSON = /father|mother|পিতা|মাতা|বাবা|মায়ের|spouse|husband|wife|স্বামী|স্ত্রী|guardian|অভিভাবক|nominee|emergency|next of kin|referee|reference (name|person|contact|phone|email)/;
  function ruleFor(desc, el) {
    const key = ruleFor0(desc, el);
    return key && key !== "father_name" && key !== "mother_name" && OTHER_PERSON.test(desc) ? null : key;
  }
  function ruleFor0(desc, el) {
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    const byAc = {"given-name": "first_name", "family-name": "last_name", name: "full_name", email: "email", tel: "phone",
                  "address-level2": "city", "country-name": "country", country: "country", organization: "current_company",
                  "organization-title": "headline", url: "portfolio"}[ac];
    if (byAc) return byAc;
    for (const r of RULES) if (r.rx.test(desc) && !(r.not && r.not.test(desc))) return r.key;
    return null;
  }

  function setValue(el, value) { // works with React/Vue/Angular controlled inputs
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
                : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
    el.focus({preventScroll: true});
    setter.call(el, value);
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
    el.dispatchEvent(new Event("blur", {bubbles: true}));
  }
  function pickOption(select, value) {
    const v = norm(value), opts = [...select.options].filter(o => !o.disabled && o.value !== "");
    const yes = /^(yes|y|true)$/.test(v), no = /^(no|n|false)$/.test(v);
    let o = opts.find(o => norm(o.text) === v || norm(o.value) === v)
      || (yes && opts.find(o => /^yes\b/.test(norm(o.text)))) || (no && opts.find(o => /^no\b/.test(norm(o.text))))
      || opts.find(o => v.length > 2 && norm(o.text).includes(v)) || opts.find(o => norm(o.text).length > 2 && v.includes(norm(o.text)));
    if (!o && /^\d+(\.\d+)?$/.test(v)) { // numeric ranges like "1-2 years"
      const n = parseFloat(v);
      o = opts.find(o => { const m = norm(o.text).match(/(\d+)\s*(?:-|to|–)\s*(\d+)/); return m && n >= +m[1] && n <= +m[2]; })
        || opts.find(o => { const m = norm(o.text).match(/^(?:less than|under|<)\s*(\d+)/); return m && n < +m[1]; });
    }
    return o || null;
  }
  function degreeLevel(v) { // "B.Sc. in CSE" -> words that appear in "Bachelor's Degree" style options
    v = norm(v);
    if (/ph\.?d|doctor/.test(v)) return ["doctor", "phd"];
    if (/m\.?sc|master|mba|m\.?a\b|m\.?s\b|meng/.test(v)) return ["master"];
    if (/b\.?sc|bachelor|bba|b\.?a\b|b\.?s\b|beng|b\.?tech/.test(v)) return ["bachelor", "undergrad"];
    return [];
  }
  const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
  function dmy(dob) { const m = (dob || "").match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/); return m ? {d: +m[1], m: +m[2], y: +m[3]} : null; }
  const pad = n => String(n).padStart(2, "0");
  function dateFor(el, dob, d) { // fit DD/MM/YYYY to the field's expected format
    const x = dmy(dob); if (!x) return dob;
    if (el.type === "date") return `${x.y}-${pad(x.m)}-${pad(x.d)}`;
    const hint = norm(el.placeholder + " " + (el.getAttribute("data-date-format") || "") + " " + d);
    const f = hint.match(/(yyyy|dd|mm)([-/. ])(yyyy|dd|mm)\2(yyyy|dd|mm)/);
    if (f) { const part = {yyyy: x.y, dd: pad(x.d), mm: pad(x.m)}; return [f[1], f[3], f[4]].map(k => part[k]).join(f[2]); }
    return `${pad(x.d)}/${pad(x.m)}/${x.y}`;
  }
  function dateSelect(el, dob, d) { // separate Day / Month / Year dropdowns
    const x = dmy(dob); if (!x) return null;
    const opts = [...el.options].filter(o => o.value !== "");
    const maxNum = Math.max(0, ...opts.map(o => +o.text.trim() || 0));
    // the options say more than the label, which is often "Day / Month / Year" for all three dropdowns
    const kind = opts.some(o => MONTHS.some(m => norm(o.text).startsWith(m))) ? "m"
      : opts.some(o => /^(19|20)\d\d$/.test(o.text.trim())) ? "y" : maxNum === 12 ? "m" : maxNum >= 28 && maxNum <= 31 ? "d"
      : /\bday\b|\bdd\b|দিন/.test(d) ? "d" : /month|\bmm\b|মাস/.test(d) ? "m" : /year|yyyy|বছর|সাল/.test(d) ? "y" : null;
    if (kind === "m") return opts.find(o => norm(o.text).startsWith(MONTHS[x.m - 1]) || +o.value === x.m || +o.text === x.m);
    if (kind === "y") return opts.find(o => +o.text === x.y || +o.value === x.y);
    if (kind === "d") return opts.find(o => +o.text === x.d || +o.value === x.d);
    return null;
  }
  function phoneFor(el, value, d) { // +8801XXXXXXXXX, or 01XXXXXXXXX where the field wants the local number
    const m = value.match(/^\+880(1\d{9})$/); if (!m) return value;
    const ml = el.maxLength;
    if (ml === 10) return m[1];
    if (ml === 11 || /01x|01\d|11 digit|without (country )?code|\(01/.test(d + " " + norm(el.placeholder))) return "0" + m[1];
    if (/^\+?880$/.test(norm(el.closest("div,td,li")?.querySelector("select, input:not([type=tel])")?.value || ""))) return "0" + m[1];
    return value;
  }
  const SYNONYMS = {
    unmarried: ["unmarried", "single", "never married", "অবিবাহিত"], married: ["married", "বিবাহিত"],
    divorced: ["divorced", "তালাকপ্রাপ্ত"], widowed: ["widow", "বিধবা", "বিপত্নীক"],
  };
  function exactChoice(items, value, textOf) { // pick an option/radio by synonym, never by substring ("unmarried" contains "married")
    const want = SYNONYMS[norm(value)] || [norm(value)];
    for (const w of want) {
      const rx = new RegExp("^" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?![a-z])"); // "yes, i am…" ok; "unmarried" ≠ "married"
      const hit = items.find(i => rx.test(norm(textOf(i)))); if (hit) return hit;
    }
    return null;
  }
  function degreeOption(el, value) {
    const lvl = degreeLevel(value), words = lvl[0] === "bachelor" ? ["bachelor", "b.sc", "bsc", "honours", "honors", "graduat"] : lvl;
    for (const w of words) {
      const o = [...el.options].find(x => { const t = norm(x.text); return t.includes(w) && !(w === "graduat" && /post|under/.test(t)); });
      if (o) return o;
    }
    return null;
  }
  function mark(el, ok) {
    el.style.outline = `2px solid ${ok ? "#0aac23" : "#f2a600"}`;
    el.style.outlineOffset = "1px";
    el.dataset.jfFilled = ok ? "1" : "review";
  }
  function shortLabel(el) { return (labelText(el) || el.placeholder || el.name || el.id || el.type || "field").replace(/\s+/g, " ").trim().slice(0, 70); }

  async function attachFile(input, file) {
    const bytes = Uint8Array.from(atob(file.base64), c => c.charCodeAt(0));
    const f = new File([bytes], file.name, {type: file.type || "application/octet-stream"});
    const dt = new DataTransfer(); dt.items.add(f);
    input.files = dt.files;
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.dispatchEvent(new Event("change", {bubbles: true}));
    // some forms use a drop zone instead of watching the input
    const zone = input.closest("[class*='drop'], [class*='upload']");
    if (zone) for (const t of ["dragenter", "dragover", "drop"]) zone.dispatchEvent(new DragEvent(t, {bubbles: true, cancelable: true, dataTransfer: dt}));
    return input.files.length > 0;
  }

  // ----------------------------------------------------------------- main fill
  async function fill(opts) {
    const v = opts.profile || {}, filled = [], review = [], overwrite = !!opts.overwrite;
    const fields = [...document.querySelectorAll("input, textarea, select")].filter(el =>
      !el.disabled && !el.readOnly && el.type !== "hidden" && el.type !== "submit" && el.type !== "button" && el.type !== "image" && el.type !== "reset");

    // 1) CV upload
    const files = fields.filter(el => el.type === "file");
    for (const el of files) {
      const d = describe(el), accept = (el.accept || "").toLowerCase();
      if (/signature|স্বাক্ষর/.test(d)) { review.push("Signature upload"); mark(el, false); continue; }
      const imageOnly = accept && /image|\.jpe?g|\.png/.test(accept) && !/pdf|doc|application/.test(accept);
      if (/photo|picture|image|headshot|avatar|passport.?size|\bpic\b|ছবি/.test(d) || imageOnly) {
        if (el.files && el.files.length && !overwrite) continue;
        if (!opts.photo) { review.push("Photo (upload one in Job Finder → My CV)"); mark(el, false); continue; }
        try { (await attachFile(el, opts.photo)) ? (filled.push("Photo"), mark(el, true)) : review.push("Photo upload"); }
        catch { review.push("Photo upload (attach it yourself)"); }
        continue;
      }
      if (/cover/.test(d)) { review.push("Cover letter upload"); mark(el, false); continue; }
      if (opts.cv && (/resume|\bcv\b|curriculum|bio.?data/.test(d) || files.length === 1)) {
        if (el.files && el.files.length && !overwrite) continue;
        try { (await attachFile(el, opts.cv)) ? (filled.push("CV / Resume file"), mark(el, true)) : review.push("CV upload"); }
        catch { review.push("CV upload (attach it yourself)"); }
      }
    }
    // 2) radio groups (Yes/No questions)
    const groups = {};
    fields.filter(el => el.type === "radio" && el.name).forEach(el => (groups[el.name] ||= []).push(el));
    for (const radios of Object.values(groups)) {
      const box = radios[0].closest("fieldset, [role='radiogroup'], [class*='question'], [class*='field']") || radios[0].parentElement?.parentElement;
      const q = norm((box?.querySelector("legend, label, [class*='label'], [class*='question']")?.innerText || "") + " " + radios[0].name);
      if (radios.some(r => r.checked) && !overwrite) continue;
      if (SKIP.test(q)) continue;
      const key = ruleFor(q, radios[0]);
      const ans = key === "__adult" ? "Yes" : key && v[key];
      if (!ans) { if (/\?|\*/.test(q)) review.push(q.slice(0, 70)); continue; }
      const r = exactChoice(radios, ans, r => labelText(r) || r.value);
      if (r) { r.click(); filled.push(q.slice(0, 50)); }
    }
    // 3) text inputs, textareas and selects
    for (const el of fields) {
      if (["file", "radio", "checkbox"].includes(el.type) || !visible(el)) continue;
      const d = describe(el);
      if (!d || SKIP.test(d)) continue;
      const hasValue = el.tagName === "SELECT" ? el.selectedIndex > 0 : !!el.value.trim();
      if (hasValue && !overwrite) continue;
      let key = ruleFor(d, el);
      if (!key && el.tagName === "SELECT" && /\b(day|month|year)\b|\bdd\b|\bmm\b|yyyy/.test(d)
          && /birth|জন্ম/.test(norm(el.closest("fieldset, tr, [class*='field'], [class*='group'], [class*='row']")?.innerText))) key = "dob";
      let value = key === "__cover" ? opts.coverLetter : key === "__adult" ? "Yes" : key ? v[key] : null;
      let check = false; // filled, but ask the user to confirm it
      if (key === "permanent_address" && !value && v.address) { value = v.address; check = true; }
      if (key === "__cover" && !value) { review.push("Cover letter (use “Write cover letter” in the extension)"); mark(el, false); continue; }
      if (!key) { if (el.required || el.getAttribute("aria-required") === "true") { review.push(shortLabel(el)); mark(el, false); } continue; }
      if (!value) { review.push(`${shortLabel(el)} (add “${key.replace(/_/g, " ")}” to your profile)`); mark(el, false); continue; }
      if (key === "phone") value = phoneFor(el, value, d);
      if (key === "dob" && el.tagName !== "SELECT") value = dateFor(el, value, d);
      if (el.tagName !== "SELECT" && el.maxLength > 0 && value.length > el.maxLength) value = value.slice(0, el.maxLength);
      if (el.tagName === "SELECT") {
        let o = key === "dob" ? dateSelect(el, value, d)
              : key === "marital_status" ? exactChoice([...el.options], value, x => x.text)
              : pickOption(el, value);
        if (!o && (key === "degree" || key === "qualification")) o = degreeOption(el, value);
        if (!o) { review.push(shortLabel(el)); mark(el, false); continue; }
        setValue(el, o.value);
      } else if (el.type === "number") {
        const n = parseFloat(value); if (isNaN(n)) { review.push(shortLabel(el)); continue; }
        setValue(el, String(n));
      } else {
        setValue(el, value);
      }
      if (check) { review.push(`${shortLabel(el)} (filled with your present address: check it)`); mark(el, false); }
      else { filled.push(shortLabel(el)); mark(el, true); }
    }
    return {frame: location.hostname, filled, review: [...new Set(review)], fields: fields.length};
  }

  // text of the job description on this page (for the AI cover letter and job tracking)
  function pageInfo() {
    const title = document.querySelector("h1")?.innerText || document.title;
    const company = document.querySelector("meta[property='og:site_name']")?.content
      || document.querySelector("[class*='company']")?.innerText || "";
    const main = document.querySelector("main, [role='main'], #content, .content, article") || document.body;
    return {url: location.href, title: (title || "").trim().slice(0, 200), company: (company || "").trim().split("\n")[0].slice(0, 120),
            text: (main.innerText || "").replace(/\n{3,}/g, "\n\n").slice(0, 25000)};
  }

  window.__jfFill = fill;
  window.__jfPageInfo = pageInfo;

  // ----------------------------------------------------------------- floating button on known application sites
  const ATS = /greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|myworkdayjobs\.com|bdjobs\.com|breezy\.hr|recruitee\.com|teamtailor\.com|bamboohr\.com|jobvite\.com|icims\.com|personio\.|rippling\.com|wellfound\.com/;
  if (window.top === window && ATS.test(location.hostname) && typeof chrome !== "undefined" && chrome.runtime?.id) {
    const addButton = () => {
      if (document.getElementById("jf-fab") || !document.querySelector("input[type='email'], input[type='file'], input[name*='name' i]")) return;
      const b = document.createElement("button");
      b.id = "jf-fab"; b.type = "button"; b.textContent = "Autofill with Job Finder";
      Object.assign(b.style, {position: "fixed", right: "18px", bottom: "18px", zIndex: 2147483647, background: "#257de0", color: "#fff",
        border: "0", borderRadius: "999px", padding: "10px 16px", font: "600 13px system-ui, sans-serif", cursor: "pointer",
        boxShadow: "0 6px 20px rgba(0,0,0,.25)"});
      b.onclick = async () => {
        b.textContent = "Filling…";
        let data;
        try { data = await chrome.runtime.sendMessage({type: "getFillData"}); }
        catch (e) { // the extension was reloaded or updated after this page opened
          b.textContent = /context invalidated/i.test(e.message) ? "Extension was updated: refresh this page" : "Extension not responding: refresh this page";
          return;
        }
        if (!data || !data.profile) { b.textContent = data && data.error ? "Start the Job Finder portal, then try again" : "Open the extension once to connect"; return; }
        const r = await fill(data);
        b.textContent = `Filled ${r.filled.length} · ${r.review.length} to check`;
        setTimeout(() => (b.textContent = "Autofill with Job Finder"), 6000);
      };
      document.body.appendChild(b);
    };
    addButton();
    let t; // forms often render after load: re-check, at most every 800 ms
    new MutationObserver(() => { clearTimeout(t); t = setTimeout(addButton, 800); }).observe(document.documentElement, {childList: true, subtree: true});
  }
})();
