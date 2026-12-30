"""Job sources: built-in boards plus any website the user connects from the portal."""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from typing import Callable
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse

import requests

from .profile import remote_eligibility, title_passes

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/124.0 Safari/537.36"}
Progress = Callable[[str], None]


# --------------------------------------------------------------------------- helpers
def strip_html(text) -> str:
    if not text:
        return ""
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", str(text), flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&#39;", "'").replace("&quot;", '"'))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def clean_url(url: str) -> str:
    if not url:
        return ""
    p = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "trk", "src"))]
    return urlunparse(p._replace(query=urlencode(q), fragment=""))


def to_date(value) -> str:
    if value in (None, "", 0):
        return ""
    try:
        if isinstance(value, (int, float)):
            if value > 1e11:  # milliseconds
                value /= 1000
            return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()
        if isinstance(value, (date, datetime)):
            return value.isoformat()[:10]
        s = str(value).strip()
        if s.lower() in ("nat", "nan", "none"):
            return ""
        if re.match(r"\d{4}-\d{2}-\d{2}", s):
            return s[:10]
        try:  # RFC 822 dates used by RSS feeds
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(s).date().isoformat()
        except (TypeError, ValueError):
            pass
        for fmt in ("%d %b %Y", "%b %d, %Y", "%d %B %Y", "%B %d, %Y"):
            try:
                return datetime.strptime(s, fmt).date().isoformat()
            except ValueError:
                pass
        return ""
    except Exception:
        return ""


def job(title, company, location, url, source, posted="", description="", mode="", eligible=""):
    return {"title": (title or "").strip(), "company": (company or "").strip(), "location": (location or "").strip(),
            "url": clean_url(url or ""), "source": source, "posted": to_date(posted),
            "description": strip_html(description)[:20000], "mode": mode, "eligible": eligible}


def get(url, **params):
    r = requests.get(url, params=params or None, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r


def location_eligibility(location: str, remote: bool) -> tuple[str, str]:
    """(mode, eligible) for an on-site/remote job from a company board."""
    loc = (location or "").lower()
    if remote or "remote" in loc or "anywhere" in loc:
        return "Remote", remote_eligibility(re.sub(r"\bremote\b[\s\-–:,(]*", "", loc).strip(" )") or "remote")
    if not loc:
        return "", "Check"
    if re.search(r"bangladesh|dhaka|chittagong|chattogram", loc):
        return "On-site/Hybrid", "Yes"
    return "On-site/Hybrid", "Relocation"


# --------------------------------------------------------------------------- built-in boards (jobspy)
def _jobspy(site, term, cfg, **kw) -> list[dict]:
    from jobspy import scrape_jobs
    if site == "linkedin":
        time.sleep(cfg.get("linkedin_pause_seconds", 8))  # LinkedIn answers 429 when hit too fast
    df = scrape_jobs(site_name=[site], search_term=term, results_wanted=cfg["results_per_search"],
                     hours_old=cfg["hours_old"], fetch_description=cfg.get("fetch_descriptions", True),
                     description_format="markdown", verbose=0, **kw)
    label = {"linkedin": "LinkedIn", "bdjobs": "Bdjobs", "indeed": "Indeed", "bayt": "Bayt", "google": "Google Jobs"}[site]
    out = []
    for r in df.to_dict("records"):
        remote = r.get("is_remote") is True or bool(kw.get("is_remote"))
        url = (r.get("job_url_direct") if site == "google" else None) or r.get("job_url")
        out.append(job(r.get("title"), r.get("company"), r.get("location"), url, label, r.get("date_posted"),
                       r.get("description"), "Remote" if remote else ""))
    return out


def _rotating_terms(cfg, key: str) -> list[str]:
    """Scraped boards get at most `terms_per_run` search terms per run, cycling through the full list
    over successive runs, so a long list doesn't trigger rate limits (LinkedIn answers HTTP 429)."""
    from . import db
    terms, n = cfg["search_terms"], max(1, int(cfg.get("terms_per_run", 8)))
    if len(terms) <= n:
        return terms
    start = (db.get_kv(f"rot:{key}", 0) or 0) % len(terms)
    db.set_kv(f"rot:{key}", (start + n) % len(terms))
    return [terms[(start + i) % len(terms)] for i in range(n)]


def _per_term(site, cfg, progress, **kw):
    out = []
    terms = _rotating_terms(cfg, site + "|" + str(kw.get("location") or kw.get("country_indeed") or ""))
    for i, t in enumerate(terms, 1):
        progress(f'searching "{t}" ({i}/{len(terms)})')
        out += _jobspy(site, t, cfg, **kw)
    return out


def b_linkedin(cfg, sc, progress):
    remote = sc.get("remote", False)
    res = _per_term("linkedin", cfg, progress, location=sc.get("location", "Bangladesh"), **({"is_remote": True} if remote else {}))
    if remote:
        for j in res:
            j["mode"], j["eligible"] = "Remote", "Check"
    return res


def b_bdjobs(cfg, sc, progress):
    return _per_term("bdjobs", cfg, progress)


def b_indeed(cfg, sc, progress):
    return [j for c in sc.get("countries", ["singapore"]) for j in _per_term("indeed", cfg, progress, country_indeed=c)]


def b_bayt(cfg, sc, progress):
    return _per_term("bayt", cfg, progress)


def b_google(cfg, sc, progress):
    loc = sc.get("location", "Dhaka, Bangladesh")
    out = []
    for t in cfg["search_terms"]:
        progress(f'searching "{t}"')
        out += _jobspy("google", t, cfg, google_search_term=f"{t} jobs in {loc} since last week")
    return out


# --------------------------------------------------------------------------- built-in boards (public APIs)
def b_himalayas(cfg, sc, progress):
    out, seen = [], set()
    for i, t in enumerate(cfg["search_terms"], 1):
        progress(f'searching "{t}" ({i}/{len(cfg["search_terms"])})')
        for page in (1, 2):
            for j in get("https://himalayas.app/jobs/api/search", q=t, page=page).json().get("jobs", []):
                if j.get("guid") in seen:
                    continue
                seen.add(j.get("guid"))
                regions = ", ".join(j.get("locationRestrictions") or []) or "Worldwide"
                out.append(job(j["title"], j.get("companyName"), regions, j.get("applicationLink"), "Himalayas",
                               j.get("pubDate"), j.get("description") or j.get("excerpt"), "Remote",
                               remote_eligibility(regions)))
            time.sleep(1)
    return out


def b_remotive(cfg, sc, progress):
    jobs = get("https://remotive.com/api/remote-jobs", category="product").json().get("jobs", [])
    progress("product category loaded, searching analyst roles")
    jobs += get("https://remotive.com/api/remote-jobs", search="analyst").json().get("jobs", [])
    return [job(j["title"], j.get("company_name"), j.get("candidate_required_location"), j.get("url"), "Remotive",
                j.get("publication_date"), j.get("description"), "Remote",
                remote_eligibility(j.get("candidate_required_location") or "")) for j in jobs]


def b_jobicy(cfg, sc, progress):
    out = []
    for tag in ("product", "product manager", "product analyst", "business analyst"):
        progress(f'tag "{tag}"')
        for j in get("https://jobicy.com/api/v2/remote-jobs", count=50, tag=tag).json().get("jobs", []):
            out.append(job(j.get("jobTitle"), j.get("companyName"), j.get("jobGeo"), j.get("url"), "Jobicy", j.get("pubDate"),
                           j.get("jobDescription") or j.get("jobExcerpt"), "Remote", remote_eligibility(j.get("jobGeo") or "")))
    return out


def b_remoteok(cfg, sc, progress):
    out = []
    for tag in ("product", "analyst"):
        progress(f'tag "{tag}"')
        for j in get("https://remoteok.com/api", tag=tag).json()[1:]:  # first element is the legal notice
            out.append(job(j.get("position"), j.get("company"), j.get("location") or "Remote", j.get("url"), "RemoteOK",
                           j.get("date"), j.get("description"), "Remote", remote_eligibility(j.get("location") or "")))
        time.sleep(2)
    return out


def b_wwr(cfg, sc, progress):
    return parse_rss(get("https://weworkremotely.com/categories/remote-product-jobs.rss").content,
                     "We Work Remotely", remote_default=True)


BUILTIN = {  # key: (name, fn, interval_min, enabled, config)
    "linkedin_bangladesh": ("LinkedIn – Bangladesh", b_linkedin, 240, True, {"location": "Bangladesh"}),
    "linkedin_remote": ("LinkedIn – Remote", b_linkedin, 240, True, {"location": "Worldwide", "remote": True}),
    "bdjobs": ("Bdjobs", b_bdjobs, 360, True, {}),
    "himalayas": ("Himalayas", b_himalayas, 120, True, {}),
    "remotive": ("Remotive", b_remotive, 720, True, {}),
    "jobicy": ("Jobicy", b_jobicy, 180, True, {}),
    "remoteok": ("RemoteOK", b_remoteok, 180, True, {}),
    "weworkremotely": ("We Work Remotely", b_wwr, 120, True, {}),
    "indeed": ("Indeed (SG / MY / UAE)", b_indeed, 360, False, {"countries": ["singapore", "malaysia", "uae"]}),
    "bayt_gulf": ("Bayt (Gulf)", b_bayt, 360, False, {}),
    "google_jobs": ("Google Jobs", b_google, 360, False, {"location": "Dhaka, Bangladesh"}),
    "linkedin_gulf_sea": ("LinkedIn – Singapore / UAE", b_linkedin, 480, False, {"location": "Singapore"}),
}


# --------------------------------------------------------------------------- connected websites
ATS = [  # (kind, url regex capturing the board id)
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
    ("lever", r"jobs\.lever\.co/([\w.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([\w.%-]+)"),
    ("workable", r"apply\.workable\.com/([\w-]+)"),
    ("smartrecruiters", r"(?:careers|jobs)\.smartrecruiters\.com/([\w-]+)"),
]


def detect(url: str) -> dict:
    """Work out how to read a URL. Returns {kind, name, url, board}."""
    url = url.strip()
    if not re.match(r"https?://", url):
        url = "https://" + url
    for kind, rx in ATS:
        m = re.search(rx, url, re.I)
        if m:
            board = m.group(1)
            return {"kind": kind, "board": board, "url": url, "name": f"{board.replace('-', ' ').title()} ({kind.title()})"}
    host = urlparse(url).netloc.replace("www.", "")
    if "{q}" in url:
        return {"kind": "search", "url": url, "name": f"{host} (search)"}
    try:
        r = get(url)
    except requests.RequestException as e:
        raise ValueError(f"Could not open {url}: {e}")
    ctype = r.headers.get("content-type", "")
    if "xml" in ctype or r.text.lstrip().startswith("<?xml") or "<rss" in r.text[:500]:
        return {"kind": "rss", "url": url, "name": f"{host} (RSS)"}
    for kind, rx in ATS:  # careers page that embeds an ATS board
        m = re.search(rx, r.text, re.I)
        if m and m.group(1).lower() not in ("embed", "js", "assets"):
            return {"kind": kind, "board": m.group(1), "url": url, "name": f"{host} ({kind.title()})"}
    if '"JobPosting"' in r.text or "'JobPosting'" in r.text:
        return {"kind": "jsonld", "url": url, "name": host}
    return {"kind": "links", "url": url, "name": host}


def parse_rss(content: bytes, source: str, remote_default=False) -> list[dict]:
    out = []
    root = ET.fromstring(content)
    items = list(root.iter("item")) or list(root.iter("{http://www.w3.org/2005/Atom}entry"))
    atom = "{http://www.w3.org/2005/Atom}"
    for it in items:
        def t(tag):
            el = it.find(tag)
            if el is None:
                el = it.find(atom + tag)
            return (el.text or "").strip() if el is not None else ""
        raw = t("title")
        link = t("link")
        if not link:
            el = it.find(atom + "link")
            link = el.get("href", "") if el is not None else ""
        company, sep, title = raw.partition(": ")
        if not sep:
            company, title = "", raw
        region = t("region") or t("location")
        mode, elig = ("Remote", remote_eligibility(region)) if remote_default else location_eligibility(region, False)
        out.append(job(title, company, region, link, source, t("pubDate") or t("published") or t("updated"),
                       t("description") or t("summary") or t("content"), mode, elig))
    return out


def _jsonld_jobs(html: str, base: str, source: str) -> list[dict]:
    from bs4 import BeautifulSoup
    out = []
    for s in BeautifulSoup(html, "lxml").find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d); continue
            if not isinstance(d, dict):
                continue
            if "@graph" in d:
                stack.extend(d["@graph"] if isinstance(d["@graph"], list) else [d["@graph"]])
            if "itemListElement" in d:
                stack.extend(x.get("item", x) if isinstance(x, dict) else x for x in d["itemListElement"])
            if d.get("@type") == "JobPosting":
                org = d.get("hiringOrganization") or {}
                loc = d.get("jobLocation") or {}
                if isinstance(loc, list):
                    loc = loc[0] if loc else {}
                addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
                if isinstance(addr, str):
                    addr = {"addressLocality": addr}
                where = ", ".join(x for x in (addr.get("addressLocality"), addr.get("addressCountry") if isinstance(addr.get("addressCountry"), str) else "") if x)
                remote = d.get("jobLocationType") == "TELECOMMUTE"
                mode, elig = location_eligibility(where, remote)
                out.append(job(d.get("title"), org.get("name") if isinstance(org, dict) else str(org), where or ("Remote" if remote else ""),
                               urljoin(base, d.get("url") or base), source, d.get("datePosted"), d.get("description"), mode, elig))
    return out


JOBBY = re.compile(r"/(jobs?|careers?|positions?|openings?|vacanc|opportunit|apply|details?|posting)", re.I)


def _link_jobs(html: str, base: str, source: str) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    host = urlparse(base).netloc.replace("www.", "")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ").split())
        if not (4 <= len(text) <= 160):
            continue
        # anchor text often contains "Title Company Location" - test the first part
        if not title_passes(text[:90]):
            continue
        href = urljoin(base, a["href"])
        if href in seen or href.rstrip("/") == base.rstrip("/"):
            continue
        if not (JOBBY.search(urlparse(href).path) or urlparse(href).netloc == urlparse(base).netloc):
            continue
        seen.add(href)
        out.append(job(text[:140], host, "", href, source, "", "", "", "Check"))
    return out


def scrape_page(url: str, source: str) -> list[dict]:
    r = get(url)
    jobs = _jsonld_jobs(r.text, url, source)
    return jobs or _link_jobs(r.text, url, source)


def fetch_custom(src: dict, cfg: dict, progress: Progress) -> list[dict]:
    kind, name = src["kind"], src["name"]
    conf = json.loads(src.get("config") or "{}")
    board = conf.get("board", "")
    if kind == "greenhouse":
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", content="true").json()
        out = []
        for j in data.get("jobs", []):
            loc = (j.get("location") or {}).get("name", "")
            mode, elig = location_eligibility(loc, False)
            out.append(job(j.get("title"), j.get("company_name") or board.title(), loc, j.get("absolute_url"), name,
                           j.get("first_published") or j.get("updated_at"), strip_html(strip_html(j.get("content"))), mode, elig))
        return out
    if kind == "lever":
        out = []
        for j in get(f"https://api.lever.co/v0/postings/{board}", mode="json").json():
            cat = j.get("categories") or {}
            loc = cat.get("location") or ", ".join(cat.get("allLocations") or [])
            mode, elig = location_eligibility(loc, j.get("workplaceType") == "remote")
            out.append(job(j.get("text"), board.title(), loc, j.get("hostedUrl"), name, j.get("createdAt"),
                           j.get("descriptionPlain") or j.get("description"), mode, elig))
        return out
    if kind == "ashby":
        data = get(f"https://api.ashbyhq.com/posting-api/job-board/{board}").json()
        out = []
        for j in data.get("jobs", []):
            mode, elig = location_eligibility(j.get("location", ""), bool(j.get("isRemote")))
            out.append(job(j.get("title"), board.title(), j.get("location"), j.get("jobUrl"), name, j.get("publishedAt"),
                           j.get("descriptionPlain") or j.get("descriptionHtml"), mode, elig))
        return out
    if kind == "workable":
        data = get(f"https://apply.workable.com/api/v1/widget/accounts/{board}", details="true").json()
        out = []
        for j in data.get("jobs", []):
            loc = ", ".join(x for x in (j.get("city"), j.get("country")) if x)
            mode, elig = location_eligibility(loc, bool(j.get("telecommuting")))
            out.append(job(j.get("title"), data.get("name") or board, loc, j.get("url") or j.get("shortlink"), name,
                           j.get("published_on"), j.get("description"), mode, elig))
        return out
    if kind == "smartrecruiters":
        data = get(f"https://api.smartrecruiters.com/v1/companies/{board}/postings", limit=100).json()
        out = []
        for j in data.get("content", []):
            l = j.get("location") or {}
            loc = ", ".join(x for x in (l.get("city"), l.get("country")) if x)
            mode, elig = location_eligibility(loc, bool(l.get("remote")))
            out.append(job(j.get("name"), (j.get("company") or {}).get("name") or board, loc,
                           f"https://jobs.smartrecruiters.com/{board}/{j.get('id')}", name, j.get("releasedDate"), "", mode, elig))
        return out
    if kind == "rss":
        return parse_rss(get(src["url"]).content, name)
    if kind == "search":
        out = []
        for i, t in enumerate(cfg["search_terms"], 1):
            progress(f'searching "{t}" ({i}/{len(cfg["search_terms"])})')
            out += scrape_page(src["url"].replace("{q}", quote_plus(t)), name)
            time.sleep(2)
        return out
    return scrape_page(src["url"], name)  # jsonld / links
