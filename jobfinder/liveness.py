"""Checks whether a saved job posting is still taking applications.

Each posting page is fetched once with a normal request. A posting counts as closed when the site removed it
(HTTP 404/410, or a redirect back to the job board), when its listing data has a deadline in the past, or when the
page says so ("No longer accepting applications" and similar). Sites that refuse automated requests are left as
"not known"; the Chrome extension reports those when you open them in your own browser."""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

import requests

from . import db
from .profile import load_config
from .sources import HEADERS

log = logging.getLogger("jobfinder")

# Sites that answer automated requests with 401/403, or build the page in the browser: no reliable server check.
UNCHECKABLE = ("indeed.", "bayt.com", "bdjobs.com", "himalayas.app", "jobicy.com", "google.com")
CLOSED_TEXT = re.compile(
    r"no longer accepting applications|not accepting applications|applications (?:are|is) (?:now )?closed"
    r"|this job (?:is no longer available|has expired|has been closed|is closed|posting (?:has )?expired|is no longer (?:open|active))"
    r"|this (?:position|vacancy|role|opening|job posting) (?:is no longer available|has been filled|has been closed|is closed|has expired)"
    r"|(?:job|position|posting) (?:is )?no longer available|the job you(?:'re| are) looking for (?:is no longer|has been|no longer)"
    r"|this job is no longer accepting|job (?:posting )?has expired|position has been filled", re.I)
LIVE_MARKERS = {"linkedin.com": ("num-applicants", "top-card-layout", "apply-button")}

STATE = {"running": False, "done": 0, "total": 0, "closed": 0, "current": "", "last_finished": None, "last_summary": ""}
_lock = threading.Lock()


def _parse_day(v: str):
    v = (v or "").strip()[:10]
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def _page_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def check_url(url: str) -> tuple[str | None, str]:
    """Returns (state, note): state is 'open', 'closed', or None when it can't be told."""
    host = urlparse(url).netloc.lower()
    if any(h in host for h in UNCHECKABLE):
        return None, "this site blocks automatic checks; the Chrome extension checks it when you open it"
    try:
        r = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
    except requests.RequestException:
        return None, "couldn't reach the site"
    if r.status_code in (404, 410):
        return "closed", "the posting was removed"
    if r.status_code != 200:
        return None, f"the site didn't allow the check (HTTP {r.status_code})"
    before, after = urlparse(url), urlparse(r.url)
    if (after.netloc.lower().removeprefix("www.") == before.netloc.lower().removeprefix("www.")
            and before.path.strip("/") and after.path.strip("/") in ("", "jobs", "remote-jobs", "careers", "positions")):
        return "closed", "the posting was removed (the link now goes to the job board)"
    if "error=true" in (after.query or ""):
        return "closed", "the posting was removed"
    html = r.text
    for v in re.findall(r'"validThrough"\s*:\s*"([^"]+)"', html):
        d = _parse_day(v)
        if d and d < date.today():
            return "closed", f"the application deadline passed on {d:%d %b %Y}"
    if "closed-job" in html:
        return "closed", "no longer accepting applications"
    m = CLOSED_TEXT.search(_page_text(html))
    if m:
        return "closed", m.group(0)[0].upper() + m.group(0)[1:].lower()
    for h, markers in LIVE_MARKERS.items():
        if h in host and not any(k in html for k in markers):
            return None, "the page didn't load fully, so it couldn't be checked"
    return "open", "the posting is live"


def save(jid: int, state: str | None, note: str, keep_known: bool = False) -> None:
    """keep_known: a check that couldn't tell (blocked, timed out) doesn't erase an earlier open/closed answer."""
    if keep_known and state is None and (db.one("SELECT hiring FROM jobs WHERE id=?", (jid,)) or {}).get("hiring"):
        return
    db.run("UPDATE jobs SET hiring=?, hiring_note=?, checked_on=? WHERE id=?", (state, note, db.now(), jid))


def check_job(jid: int) -> dict:
    j = db.one("SELECT url FROM jobs WHERE id=?", (jid,))
    if not j:
        return {"error": "not found"}
    state, note = check_url(j["url"])
    save(jid, state, note, keep_known=True)
    r = db.one("SELECT hiring, hiring_note, checked_on FROM jobs WHERE id=?", (jid,))
    return {**r, "result": state, "result_note": note}


def due_ids(limit: int, max_age_hours: int = 24) -> list[int]:
    """Jobs worth checking: matching, not applied to, not already closed, not checked recently, best scores first."""
    cutoff = (datetime.now() - timedelta(hours=max_age_hours)).isoformat()
    rows = db.rows("""SELECT id, url FROM jobs WHERE score>=? AND status='Not Applied' AND coalesce(hiring,'')!='closed'
                      AND (checked_on IS NULL OR checked_on<?) ORDER BY score DESC, posted DESC""",
                   (load_config()["min_score"], cutoff))
    out = []
    for r in rows:
        if any(h in urlparse(r["url"]).netloc.lower() for h in UNCHECKABLE):
            continue
        out.append(r["id"])
        if len(out) >= limit:
            break
    return out


def _run(ids: list[int], busy) -> None:
    last_hit: dict[str, float] = {}
    skip_hosts: set[str] = set()
    closed = 0
    for i, jid in enumerate(ids, 1):
        if busy():  # a scrape started: stop, so the two don't trip the sites' rate limits together
            break
        j = db.one("SELECT url, title FROM jobs WHERE id=?", (jid,))
        if not j:
            continue
        host = urlparse(j["url"]).netloc.lower()
        if host in skip_hosts:
            continue
        gap = 6 if "linkedin" in host else 2  # be gentle: one request every few seconds per site
        wait = last_hit.get(host, 0) + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        with _lock:
            STATE.update(done=i - 1, current=j["title"] or "")
        state, note = check_url(j["url"])
        last_hit[host] = time.time()
        if note.startswith("the site didn't allow") and ("429" in note or "999" in note):
            skip_hosts.add(host)  # rate limited: leave the rest of this site for the next round
            continue
        save(jid, state, note, keep_known=True)
        closed += state == "closed"
    with _lock:
        STATE.update(running=False, done=len(ids), current="", closed=closed, last_finished=db.now(),
                     last_summary=f"Checked {len(ids)} job(s): {closed} no longer hiring")
    db.set_kv("last_hiring_check", db.now())
    log.info("Hiring check: %s", STATE["last_summary"])


def start(ids: list[int], busy=lambda: False) -> bool:
    with _lock:
        if STATE["running"] or not ids:
            return False
        STATE.update(running=True, done=0, total=len(ids), closed=0, current="")
    threading.Thread(target=_run, args=(ids, busy), daemon=True, name="hiring-check").start()
    return True


def snapshot() -> dict:
    with _lock:
        return dict(STATE)
