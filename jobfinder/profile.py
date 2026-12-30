"""Settings, CV parsing, skill extraction, job scoring and CV suggestions."""
from __future__ import annotations

import io
import json
import re
import threading
from collections import Counter
from functools import lru_cache

from . import CONFIG_PATH, db

_cfg_lock = threading.Lock()

# --------------------------------------------------------------------------- settings
DEFAULTS = {
    "search_terms": ["Associate Product Manager", "Product Analyst", "Junior Product Manager",
                     "Product Owner", "Business Analyst", "Product Executive"],
    "min_score": 40, "hours_old": 336, "results_per_search": 25,
    "fetch_descriptions": True, "linkedin_pause_seconds": 8,
    "drop_remote_jobs_not_open_to_bangladesh": True,
    "experience_years": 1.5,
    "scheduler_enabled": True, "discover_every_hours": 24,
    "title_core_keywords": [], "title_adjacent_keywords": [], "title_exclude_keywords": [],
    "junior_keywords": [], "location_bonus_keywords": ["bangladesh", "dhaka"],
    "remote_ok_regions": ["worldwide", "anywhere", "global", "asia", "apac", "bangladesh"],
}


def clean_terms(items) -> list[str]:
    """Tidy pasted lists: trailing backslashes, broken dashes, blanks, duplicates."""
    out, seen = [], set()
    for t in items or []:
        t = re.sub(r"\s+", " ", str(t).replace("\ufffd", "-").replace("\u2013", "-").replace("\u2014", "-")).strip().rstrip("\\").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower()); out.append(t)
    return out


def load_config() -> dict:
    with _cfg_lock:
        cfg = dict(DEFAULTS)
        if CONFIG_PATH.exists():
            cfg.update({k: v for k, v in json.loads(CONFIG_PATH.read_text(encoding="utf-8")).items()
                        if not k.startswith("_")})
        cfg["search_terms"] = clean_terms(cfg["search_terms"])
        return cfg


def save_config(updates: dict) -> dict:
    with _cfg_lock:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        raw.update(updates)
        CONFIG_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    _patterns.cache_clear()
    return load_config()


# --------------------------------------------------------------------------- skill vocabulary
# canonical name -> aliases (matched case-insensitively on word boundaries)
SKILLS: dict[str, list[str]] = {
    # product
    "Product strategy": ["product strategy", "product vision"],
    "Roadmapping": ["roadmap", "roadmapping"],
    "PRD writing": ["prd", "product requirement", "requirements document"],
    "SRS / requirements": ["srs", "software requirement", "requirement gathering", "requirements gathering",
                           "requirement analysis", "requirements analysis", "functional spec", "business requirement"],
    "User stories": ["user stor", "acceptance criteria"],
    "Backlog management": ["backlog", "prioriti"],
    "Product discovery": ["product discovery", "discovery"],
    "Product lifecycle": ["product lifecycle", "end-to-end product", "go-to-market", "gtm", "launch"],
    "Stakeholder management": ["stakeholder"],
    "Cross-functional collaboration": ["cross-functional", "cross functional"],
    "Client communication": ["client communication", "client-facing", "client facing", "client requirement",
                             "customer-facing", "pre-sales", "presales"],
    "Agile": ["agile"], "Scrum": ["scrum", "sprint"], "Kanban": ["kanban"],
    "A/B testing": ["a/b test", "ab test", "experimentation", "split test"],
    "KPIs & metrics": ["kpi", "okr", "north star", "success metric", "product metric"],
    "Market research": ["market research", "competitive analysis", "competitor analysis"],
    "User research": ["user research", "user interview", "usability test", "customer interview"],
    "Customer journey mapping": ["journey map", "customer journey", "user journey"],
    "Product analytics": ["product analytics", "funnel analysis", "cohort", "retention analysis"],
    "Pricing": ["pricing", "monetization"],
    "Process improvement": ["process improvement", "process optimization", "inefficienc"],
    "Project management": ["project management", "milestone", "project plan"],
    "Documentation": ["documentation", "technical writing"],
    "Client onboarding": ["client onboarding", "customer onboarding", "onboarding clients", "onboard clients", "merchant onboarding"],
    # data
    "Data analysis": ["data analy", "analyze data", "analyse data", "analytical skill", "data-driven", "data driven", "actionable insight"],
    "SQL": ["sql"], "Python": ["python"], "R": [r"\br\b"], "Excel": ["excel", "spreadsheet"],
    "Google Sheets": ["google sheets"], "Power BI": ["power bi", "powerbi"], "Tableau": ["tableau"],
    "Looker": ["looker"], "Metabase": ["metabase"], "Google Analytics": ["google analytics", "ga4"],
    "Mixpanel": ["mixpanel"], "Amplitude": ["amplitude"], "Hotjar": ["hotjar"],
    "Dashboards": ["dashboard"], "Statistics": ["statistic", "regression", "hypothesis test"],
    "Data visualization": ["data visuali"], "Pandas": ["pandas"], "BigQuery": ["bigquery"],
    "Snowflake": ["snowflake"], "dbt": ["dbt"], "ETL": ["etl", "data pipeline"],
    "Machine learning": ["machine learning", r"\bml\b", "deep learning"], "AI / LLMs": [r"\bai\b", "artificial intelligence", "llm", "generative ai", "genai"],
    "PyTorch": ["pytorch"], "TensorFlow": ["tensorflow"], "Computer vision": ["computer vision", "vision ai", "image recognition"],
    # design
    "Figma": ["figma"], "FigJam": ["figjam"], "Wireframing": ["wirefram"], "Prototyping": ["prototyp"],
    "UI/UX design": ["ui/ux", "ux design", "ui design", "user experience", "user interface", "ux "],
    "Design systems": ["design system", "component library"], "Adobe Illustrator": ["illustrator"],
    "Miro": ["miro"], "Accessibility": ["accessibility", "wcag"],
    # engineering
    "JavaScript": ["javascript"], "TypeScript": ["typescript"], "React": ["react"], "Next.js": ["next.js", "nextjs"],
    "Node.js": ["node.js", "nodejs"], "HTML/CSS": ["html", "css"], "Tailwind CSS": ["tailwind"],
    "PHP": ["php"], "Flutter": ["flutter"], "Mobile apps": ["mobile app", "android", "ios app"],
    "REST APIs": ["rest api", "restful", r"\bapis?\b"], "PostgreSQL": ["postgres"], "MySQL": ["mysql"],
    "Supabase": ["supabase"], "Prisma": ["prisma"], "Firebase": ["firebase"], "Git": [r"\bgit\b", "github"],
    "Cloud (AWS/GCP/Azure)": ["aws", "gcp", "google cloud", "azure"], "System design": ["system design", "architecture"],
    "SaaS": ["saas"], "B2B": ["b2b"], "B2C": ["b2c"], "Technical background": ["computer science", "technical background", "engineering background"],
    # tools
    "Jira": ["jira"], "Confluence": ["confluence"], "Notion": ["notion"], "Trello": ["trello"], "Asana": ["asana"],
    "Slack": ["slack"], "Linear": ["linear.app", "linear "], "Salesforce": ["salesforce"], "HubSpot": ["hubspot"],
    "ClickUp": ["clickup"], "Zapier": ["zapier", "no-code", "low-code"],
    # domains
    "Retail / FMCG": ["retail", "fmcg", "cpg", "merchandis", "posm"], "E-commerce": ["e-commerce", "ecommerce", "marketplace"],
    "Fintech": ["fintech", "payment", "banking", "mfs", "bkash"], "Logistics": ["logistics", "supply chain", "last-mile", "last mile", "courier", "fleet management"],
    "EdTech": ["edtech", "education technology"], "HealthTech": ["healthtech", "health tech"],
    "Field force / sales ops": ["field force", "sales force automation", "field sales", "route plan", "pjp"],
    "Google Maps API": ["google maps"], "Geolocation": ["geotag", "gps", "geolocation"],
    # soft
    "Communication": ["communication skill", "written and verbal", "verbal and written", "excellent communication"],
    "Problem solving": ["problem solving", "problem-solving"], "Leadership": ["leadership", "team lead"],
    "English fluency": ["fluent in english", "english proficiency", "english fluency"],
    "Bangla": ["bangla", "bengali"],
}


@lru_cache(maxsize=1)
def _skill_rx() -> dict[str, re.Pattern]:
    out = {}
    for name, aliases in SKILLS.items():
        parts = []
        for a in aliases:
            if a.startswith(r"\b"):
                parts.append(a)
            else:
                right = r"(?![a-z0-9])" if len(a.strip()) <= 4 else ""
                parts.append(r"(?<![a-z0-9])" + re.escape(a) + right)
        out[name] = re.compile("|".join(parts), re.I)
    return out


def find_skills(text: str) -> list[str]:
    text = text or ""
    return [name for name, rx in _skill_rx().items() if rx.search(text)]


# --------------------------------------------------------------------------- CV
def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    if name.endswith(".docx"):
        import zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))
    return data.decode("utf-8", "ignore")


def estimate_experience(cv_text: str) -> float | None:
    """Rough years of work experience from 'Mon YYYY - Mon YYYY / Present' ranges in the EXPERIENCE section."""
    from datetime import date
    m = re.search(r"experience(.*?)(projects|education|achievements|skills|$)", cv_text, re.I | re.S)
    section = m.group(1) if m else ""
    months = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
    total, spans = 0, []
    for a, ya, b, yb in re.findall(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\s*[-–]\s*([A-Za-z]{3,7})[a-z]*\.?\s*(\d{4})?", section):
        try:
            start = int(ya) * 12 + months[a.lower()[:3]]
            if b.lower().startswith("present") or b.lower().startswith("curr"):
                t = date.today(); end = t.year * 12 + t.month
            else:
                end = int(yb) * 12 + months[b.lower()[:3]]
            spans.append((start, end))
        except (KeyError, ValueError):
            continue
    if not spans:
        return None
    spans.sort()
    cur_s, cur_e = spans[0]
    for s, e in spans[1:]:  # merge overlaps
        if s <= cur_e:
            cur_e = max(cur_e, e)
        else:
            total += cur_e - cur_s; cur_s, cur_e = s, e
    total += cur_e - cur_s
    return round(total / 12, 1)


def get_profile() -> dict:
    p = db.get_kv("profile", {}) or {}
    p.setdefault("cv_text", ""); p.setdefault("cv_file", ""); p.setdefault("cv_uploaded", "")
    p.setdefault("extra_skills", []); p.setdefault("removed_skills", [])
    detected = find_skills(p["cv_text"])
    p["detected_skills"] = detected
    p["skills"] = sorted((set(detected) | set(p["extra_skills"])) - set(p["removed_skills"]))
    return p


def set_cv(filename: str, data: bytes) -> dict:
    from . import CV_DIR
    text = extract_text(filename, data)
    if len(text.strip()) < 100:
        raise ValueError("Could not read text from this file. Upload a text-based PDF, DOCX or TXT.")
    CV_DIR.mkdir(exist_ok=True)
    (CV_DIR / filename).write_bytes(data)
    p = db.get_kv("profile", {}) or {}
    p.update(cv_text=text, cv_file=filename, cv_uploaded=db.now())
    db.set_kv("profile", p)
    yrs = estimate_experience(text)
    if yrs is not None:
        save_config({"experience_years": yrs})
    return get_profile()


def update_skills(extra: list[str], removed: list[str]) -> dict:
    p = db.get_kv("profile", {}) or {}
    p.update(extra_skills=sorted(set(extra)), removed_skills=sorted(set(removed)))
    db.set_kv("profile", p)
    return get_profile()


# --------------------------------------------------------------------------- scoring
def _kw(words, whole=True):
    parts = []
    for w in words:
        w = w.lower().strip()
        if w:
            parts.append(r"(?<![a-z0-9])" + re.escape(w) + (r"(?![a-z0-9])" if whole or len(w) <= 3 else ""))
    return re.compile("|".join(parts) or r"(?!x)x", re.I)


@lru_cache(maxsize=1)
def _patterns():
    c = load_config()
    return {
        # every search term also counts as a core job title, so new roles you search for are not filtered out
        "core": _kw(c["title_core_keywords"] + [t.lower() for t in c["search_terms"]]), "adj": _kw(c["title_adjacent_keywords"]),
        "excl": _kw(c["title_exclude_keywords"]), "junior": _kw(c["junior_keywords"]),
        "bd": _kw(c["location_bonus_keywords"], False), "remote_ok": _kw(c["remote_ok_regions"], False),
    }


RE_YEARS = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years|yrs)(?:'|’)?(?:\s+of)?[^.]{0,40}?experience", re.I)


def remote_eligibility(region_text: str) -> str:
    """Yes = open to Bangladesh / worldwide, No = restricted elsewhere, Check = unclear."""
    r = (region_text or "").strip().lower()
    if not r or r == "remote":
        return "Check"
    pt = _patterns()
    return "Yes" if (pt["remote_ok"].search(r) or pt["bd"].search(r)) else "No"


def title_passes(title: str) -> bool:
    pt = _patterns()
    t = (title or "").lower()
    return bool(t) and not pt["excl"].search(t) and bool(pt["core"].search(t) or pt["adj"].search(t))


def score_job(j: dict, profile: dict | None = None) -> dict | None:
    """Return scoring fields for a job, or None if the title is not a fit at all."""
    cfg, pt = load_config(), _patterns()
    profile = profile or get_profile()
    title = (j.get("title") or "").lower()
    if not title or pt["excl"].search(title):
        return None
    if pt["core"].search(title):
        pts, reasons = 50, ["core role"]
    elif pt["adj"].search(title):
        pts, reasons = 35, ["related role"]
    else:
        return None
    if pt["junior"].search(title):
        pts += 10; reasons.append("junior/associate level")

    desc = j.get("description") or ""
    jd_skills = set(find_skills(desc + " " + title))
    mine = set(profile["skills"])
    matched = sorted(jd_skills & mine)
    missing = sorted(jd_skills - mine)
    pts += min(len(matched) * 2, 25)
    if jd_skills:
        cover = len(matched) / len(jd_skills)
        pts += round((cover - 0.5) * 10)  # -5 .. +5 depending on how much of the JD you cover

    loc = f'{j.get("location", "")} {j.get("mode", "")}'.lower()
    if pt["bd"].search(loc):
        pts += 15; reasons.append("Bangladesh")
    elig = j.get("eligible") or ""
    if elig == "No":
        if cfg["drop_remote_jobs_not_open_to_bangladesh"]:
            return None
        pts -= 25
    elif elig == "Yes" and "Bangladesh" not in reasons:
        pts += 15; reasons.append("remote, open worldwide")
    elif elig == "Relocation":
        pts -= 15; reasons.append("on-site abroad (relocation)")

    years = [int(m.group(1)) for m in RE_YEARS.finditer(desc) if int(m.group(1)) <= 15]
    exp = min(years) if years else None
    have = float(cfg.get("experience_years") or 0)
    if exp is not None:
        gap = exp - have
        if gap >= 3:
            pts -= 20
        elif gap >= 1.5:
            pts -= 8
        elif gap <= 0:
            pts += 5

    why = "; ".join(reasons) + (f"; CV skills: {', '.join(matched[:8])}" if matched else "")
    return {"score": max(0, min(100, pts)), "exp_years": exp, "why": why,
            "matched": json.dumps(matched), "missing": json.dumps(missing)}


# --------------------------------------------------------------------------- suggestions
def job_tips(job: dict, profile: dict | None = None) -> list[str]:
    """Rule-based advice for tailoring the CV / application to one job."""
    profile = profile or get_profile()
    cfg = load_config()
    matched = json.loads(job.get("matched") or "[]")
    missing = json.loads(job.get("missing") or "[]")
    tips = []
    if matched:
        tips.append(f"Put these in your summary and first bullets, using the posting's own words: {', '.join(matched[:6])}.")
    if missing:
        tips.append(f"The posting mentions {', '.join(missing[:6])}, and they are not on your CV. If you have used any of them "
                    "(in projects, courses or at work), add them. Otherwise say in your cover letter that you are learning them.")
    exp = job.get("exp_years")
    have = float(cfg.get("experience_years") or 0)
    if exp is not None and exp > have:
        tips.append(f"They ask for {exp}+ years and you have about {have:g}. Make up for it by putting numbers first "
                    "(data volumes, launches, users, awards) and count any products you shipped yourself as real product ownership.")
    t = (job.get("title") or "").lower()
    if "owner" in t:
        tips.append("For a Product Owner role, lead with backlog grooming, writing user stories or SRS documents, and agile delivery with the dev team.")
    elif "analyst" in t and "business" in t:
        tips.append("For a Business Analyst role, lead with requirement gathering, SRS and functional specs, process gap analysis and client sessions.")
    elif "analyst" in t:
        tips.append("For a Product Analyst role, lead with SQL/Python analysis, KPI frameworks and dashboards. Quantify the insights that led to feature changes.")
    elif "manager" in t or "apm" in t:
        tips.append("For a PM role, frame your work as product ownership: discovery, the SRS, priorities, the launch and the metrics. Link your Figma prototypes.")
    if "design" in t or "ux" in t:
        tips.append("Put a link to your Figma or design portfolio at the top of the CV.")
    if job.get("eligible") == "Check":
        tips.append("The posting doesn't say which countries they hire from. Check that they accept candidates in Bangladesh, or contractors through Deel/Remote, before applying.")
    if job.get("mode") == "Remote" or job.get("eligible") == "Yes":
        tips.append("For remote roles, mention async communication, your time-zone overlap (GMT+6) and the tools you use (Jira, Notion, Slack).")
    return tips


def insights(jobs: list[dict], profile: dict | None = None) -> dict:
    """Aggregate what matching job descriptions ask for vs. what the CV shows."""
    profile = profile or get_profile()
    mine = set(profile["skills"])
    with_desc = [j for j in jobs if j.get("has_desc")]
    n = len(with_desc) or 1
    demand = Counter()
    for j in with_desc:
        for s in set(json.loads(j.get("matched") or "[]")) | set(json.loads(j.get("missing") or "[]")):
            demand[s] += 1
    missing = [{"skill": s, "jobs": c, "pct": round(c / n * 100)} for s, c in demand.most_common() if s not in mine][:15]
    strong = [{"skill": s, "jobs": c, "pct": round(c / n * 100)} for s, c in demand.most_common() if s in mine][:15]
    titles = Counter()
    for j in jobs:
        t = re.sub(r"\s*[\(\[\-–|,].*$", "", j.get("title") or "").strip()
        if t:
            titles[t.title()] += 1
    exps = [j["exp_years"] for j in with_desc if j.get("exp_years") is not None]
    reachable = sum(1 for e in exps if e <= (load_config().get("experience_years") or 0) + 1)
    tips = []
    if missing:
        top = ", ".join(m["skill"] for m in missing[:5])
        tips.append(f"Most asked-for skills that your CV doesn't show: {top}. If you have used any of them, add them to the Skills section. "
                    "If not, a short course or a small side project would fill the gap quickly.")
    if strong:
        tips.append(f"Your strongest selling points for these roles are {', '.join(s['skill'] for s in strong[:5])}. Keep them near the top of the CV.")
    if exps:
        tips.append(f"{reachable} of {len(exps)} postings that state an experience requirement ask for at most "
                    f"{(load_config().get('experience_years') or 0) + 1:g} years. Apply to those first.")
    if titles:
        tips.append(f"The most common job titles are {', '.join(t for t, _ in titles.most_common(4))}. Use the same wording in your LinkedIn headline so recruiters' searches find you.")
    yrs = load_config().get("experience_years") or 0
    if re.search(r"\b(sr\.?|senior)\b", profile.get("cv_text", "")[:400], re.I) and yrs < 3:
        tips.append("When you apply for associate or junior roles, keep your current job title and show the scope behind it: "
                    "users, data volume and results.")
    return {"missing": missing, "strong": strong, "jobs_with_description": len(with_desc),
            "top_titles": [{"title": t, "jobs": c} for t, c in titles.most_common(8)], "tips": tips}
