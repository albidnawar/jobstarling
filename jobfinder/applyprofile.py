"""Application profile for the Chrome autofill extension: fields parsed from the CV plus your saved answers."""
from __future__ import annotations

import datetime as dt
import io
import re

from . import CV_DIR, db
from .profile import SKILLS, get_profile, load_config

PHOTO_FILE = "photo.jpg"

# (key, label, kind) - kind "text" | "long" | "choice:<a>|<b>" | "section" (a heading in the portal form)
FIELDS = [
    ("_s_contact", "Name & contact", "section"),
    ("first_name", "First name", "text"), ("last_name", "Last name", "text"), ("full_name", "Full name", "text"),
    ("email", "Email", "text"), ("phone", "Phone (+8801XXXXXXXXX)", "text"),
    ("linkedin", "LinkedIn URL", "text"), ("github", "GitHub URL", "text"), ("portfolio", "Portfolio / website URL", "text"),
    ("_s_personal", "Personal details (common on Bangladeshi forms)", "section"),
    ("father_name", "Father's name", "text"), ("mother_name", "Mother's name", "text"),
    ("dob", "Date of birth (DD/MM/YYYY)", "text"), ("nid", "National ID (NID) number", "text"),
    ("marital_status", "Marital status", "choice:Unmarried|Married|Divorced|Widowed"),
    ("nationality", "Nationality", "text"),
    ("address", "Present address", "text"), ("permanent_address", "Permanent address (blank = same as present)", "text"),
    ("city", "City / district", "text"), ("country", "Country", "text"), ("location", "Location (City, Country)", "text"),
    ("_s_edu", "Education", "section"),
    ("qualification", "Educational qualification (short, e.g. BSc)", "text"),
    ("school", "Institute / university name", "text"), ("degree", "Degree (full name)", "text"),
    ("discipline", "Field of study", "text"), ("gpa", "GPA / CGPA", "text"), ("grad_year", "Graduation year", "text"),
    ("_s_work", "Work", "section"),
    ("headline", "Headline / current title", "text"), ("current_company", "Current company", "text"),
    ("years_experience", "Years of experience", "text"),
    ("skills", "Skills (comma separated)", "long"), ("summary", "Short summary / About me", "long"),
    ("_s_q", "Common questions", "section"),
    ("salary", "Expected salary", "text"), ("notice", "Notice period / earliest start", "text"),
    ("work_auth", "Authorised to work in the job's country?", "choice:Yes|No"),
    ("sponsorship", "Need visa sponsorship?", "choice:Yes|No"),
    ("relocate", "Willing to relocate?", "choice:Yes|No"),
    ("remote_ok", "Open to remote work?", "choice:Yes|No"),
    ("timezone", "Time zone", "text"), ("hear", "How did you hear about us?", "text"),
    ("pronouns", "Pronouns (optional)", "text"),
]


VALUE_KEYS = [k for k, _, kind in FIELDS if kind != "section"]


def normalize_phone(v: str) -> str:
    """01712-345678 / +880 1712 345678 -> +8801712345678 (other countries: digits with a leading +)."""
    v = (v or "").strip()
    digits = re.sub(r"\D", "", v)
    if not digits:
        return v
    if re.fullmatch(r"01\d{9}", digits):
        return "+88" + digits
    if re.fullmatch(r"8801\d{9}", digits):
        return "+" + digits
    return ("+" if v.startswith("+") else "") + digits


def normalize_date(v: str) -> str:
    """Store dates as DD/MM/YYYY; accepts DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY or YYYY-MM-DD."""
    v = (v or "").strip()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", v)
    if m:
        return f"{int(m[3]):02d}/{int(m[2]):02d}/{m[1]}"
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", v)
    if m:
        return f"{int(m[1]):02d}/{int(m[2]):02d}/{m[3]}"
    return v


def _first(rx, text, flags=re.I, group=0):
    m = re.search(rx, text, flags)
    return m.group(group).strip() if m else ""


def _section(text, name):
    m = re.search(rf"^\s*{name}\s*$(.*?)(?=^\s*[A-Z][A-Z &]{{3,}}\s*$|\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def _url(u):
    return ("https://" + u) if u and not u.startswith("http") else u


def parse_cv(text: str) -> dict:
    """Best-effort extraction of contact, education and current role from CV text."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    out: dict[str, str] = {}
    if not lines:
        return out
    name = lines[0]
    if len(name.split()) <= 5 and not re.search(r"@|\d", name):
        out["full_name"] = name.title() if name.isupper() else name
        parts = out["full_name"].split()
        out["first_name"], out["last_name"] = parts[0], " ".join(parts[1:])
    head = "\n".join(lines[:6])
    out["email"] = _first(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    out["phone"] = normalize_phone(_first(r"\+?\d[\d\s()-]{8,}\d", head) or _first(r"\+?\d[\d\s()-]{8,}\d", text))
    out["linkedin"] = _url(_first(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w%-]+/?", text))
    out["github"] = _url(_first(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+(?=[\s|/]|$)", text))
    site = _first(r"(?:https?://)?[\w-]+\.github\.io[\w/.-]*", text) or \
        _first(r"(?:https?://)?(?:www\.)?(?!linkedin|github)[\w-]+\.(?:com|io|dev|me|net|org|xyz)(?:/[\w/.-]*)?(?=\s|$)", head)
    if site and "@" not in site:
        out["portfolio"] = _url(site)
    for l in lines[1:6]:
        if re.fullmatch(r"[A-Z][\w .'-]+,\s*[A-Z][\w .'-]+", l) and "@" not in l:
            out["location"] = l
            out["city"], out["country"] = [x.strip() for x in l.split(",", 1)]
            break
    if len(lines) > 1 and not re.search(r"@|\d|,", lines[1]) and len(lines[1]) < 60:
        out["headline"] = lines[1]

    summary = _section(text, "SUMMARY")
    if summary:
        out["summary"] = re.sub(r"\s+", " ", summary)[:1200]
    edu = _section(text, "EDUCATION")
    if edu:
        e = [l.strip() for l in edu.splitlines() if l.strip()]
        deg = next((l for l in e if re.search(r"b\.?sc|bachelor|m\.?sc|master|bba|mba|b\.?a\b|ph\.?d|degree", l, re.I)), "")
        if deg:
            deg_clean = re.sub(r"\s*(?:[A-Z][a-z]{2}\s+)?\d{4}\s*[-–]\s*(?:[A-Z][a-z]{2}\s+)?(\d{4}|Present)\s*$", "", deg)
            out["degree"] = deg_clean.strip()
            m = re.search(r"\b(?:in|of)\s+(.+)$", deg_clean)
            if m:
                out["discipline"] = m.group(1).strip()
            years = re.findall(r"\d{4}", deg)
            if years:
                out["grad_year"] = years[-1]
            i = e.index(deg)
            if i + 1 < len(e):
                uni = re.split(r"\s+(?:C?GPA)\b", e[i + 1])[0].strip()
                out["school"] = uni
                out["gpa"] = _first(r"C?GPA:?\s*([\d.]+\s*/\s*[\d.]+)", e[i + 1], group=1)
    exp = _section(text, "EXPERIENCE")
    if exp:
        first = exp.splitlines()[0]
        m = re.match(r"(.+?)\s*[|@,–-]\s*(.+?)(?:\s+[A-Z][a-z]{2}\s+\d{4}.*)?$", first)
        if m:
            out.setdefault("headline", m.group(1).strip())
            out["current_company"] = m.group(2).strip()
    return {k: v for k, v in out.items() if v}


def _auto_values() -> dict:
    """Values derived from the CV and settings, before your saved edits."""
    p = get_profile()
    parsed = parse_cv(p["cv_text"])
    defaults = {
        "years_experience": f'{load_config().get("experience_years", 0):g}',
        "skills": ", ".join(sorted(p["skills"], key=lambda k: list(SKILLS).index(k) if k in SKILLS else 999)),
        "timezone": "GMT+6 (Asia/Dhaka)" if "bangladesh" in parsed.get("country", "").lower() else "",
        "remote_ok": "Yes",
        "hear": "Job board",
        "nationality": "Bangladeshi" if "bangladesh" in parsed.get("country", "").lower() else "",
        "qualification": _short_degree(parsed.get("degree", "")),
    }
    return {k: parsed.get(k) or defaults.get(k, "") for k in VALUE_KEYS}, parsed, p


def _short_degree(degree: str) -> str:
    for rx, short in [(r"ph\.?\s?d|doctor", "PhD"), (r"\bm\.?\s?sc|master of science", "MSc"), (r"\bmba\b", "MBA"),
                      (r"\bbba\b", "BBA"), (r"\bb\.?\s?sc|bachelor of science", "BSc"), (r"\bb\.?\s?a\b|bachelor of arts", "BA"),
                      (r"master", "Masters"), (r"bachelor", "Bachelors")]:
        if re.search(rx, degree, re.I):
            return short
    return ""


def photo_info() -> dict | None:
    info = db.get_kv("photo", None)
    return info if info and (CV_DIR / PHOTO_FILE).is_file() else None


def set_photo(data: bytes) -> dict:
    """Save a square 300x300 JPEG under 100 KB: the strictest size common application forms ask for."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    side = min(im.size)  # centre square crop
    left, top = (im.width - side) // 2, (im.height - side) // 2
    im = im.crop((left, top, left + side, top + side)).resize((300, 300), Image.LANCZOS)
    for q in (92, 85, 78, 70, 60, 50):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= 100_000:
            break
    CV_DIR.mkdir(exist_ok=True)
    (CV_DIR / PHOTO_FILE).write_bytes(buf.getvalue())
    info = {"width": 300, "height": 300, "bytes": buf.tell(), "uploaded": db.now()}
    db.set_kv("photo", info)
    return info


def age_from_dob(dob: str) -> str:
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", dob or "")
    if not m:
        return ""
    d, mo, y = int(m[1]), int(m[2]), int(m[3])
    t = dt.date.today()
    return str(t.year - y - ((t.month, t.day) < (mo, d)))


def get_application_profile() -> dict:
    auto, parsed, p = _auto_values()
    saved = db.get_kv("app_profile", {}) or {}
    values = {k: saved.get(k) or auto[k] for k in auto}
    values["age"] = age_from_dob(values.get("dob", ""))  # derived, for forms that ask for age
    photo = photo_info()
    if photo:
        photo = {**photo, "name": re.sub(r"\W+", "_", values.get("full_name") or "candidate").strip("_") + "_photo.jpg"}
    return {"values": values, "fields": [{"key": k, "label": l, "kind": t} for k, l, t in FIELDS],
            "from_cv": sorted(parsed), "saved": sorted(k for k, v in saved.items() if v),
            "cv_file": p["cv_file"], "cv_uploaded": p["cv_uploaded"], "photo": photo}


def save_application_profile(values: dict) -> dict:
    """Store only what differs from the CV-derived value, so uploading a new CV still updates the rest."""
    auto = _auto_values()[0]
    saved = db.get_kv("app_profile", {}) or {}
    for k, v in values.items():
        if k not in auto:
            continue
        v = str(v or "").strip()
        if k == "phone":
            v = normalize_phone(v)
        elif k == "dob":
            v = normalize_date(v)
        if v and v != auto[k]:
            saved[k] = v
        else:
            saved.pop(k, None)
    db.set_kv("app_profile", saved)
    return get_application_profile()


def template_cover_letter(v: dict, title: str, company: str) -> str:
    company = company or "your company"
    role = title or "this role"
    current = f' as {v["headline"]} at {v["current_company"]}' if v.get("headline") and v.get("current_company") else ""
    skills = [x.strip() for x in v.get("skills", "").split(",") if x.strip()][:5]
    return (f"Dear Hiring Team at {company},\n\n"
            f"I am applying for the {role} position. In my current work{current}, I gather requirements, write "
            f"specifications, analyse data and work with engineering and business teams to ship product improvements"
            + (f", drawing on {', '.join(skills[:-1])} and {skills[-1]}" if len(skills) > 1 else "") + ".\n\n"
            f"I would welcome the chance to bring the same ownership and data-driven approach to {company}. "
            f"My CV is attached, and I would be glad to discuss how I can help your team.\n\n"
            f"Kind regards,\n{v.get('full_name', '')}\n{v.get('email', '')} | {v.get('phone', '')}"
            + (f"\n{v['linkedin']}" if v.get("linkedin") else ""))
