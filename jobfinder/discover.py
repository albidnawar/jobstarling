"""Searches the web for job boards and company career pages worth connecting.

Uses DuckDuckGo (the ddgs package): Google blocks automated searches, while DuckDuckGo
serves results without an API key. Results are stored as suggestions for the portal.
"""
from __future__ import annotations

import re
import time
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from . import db
from .profile import load_config
from .sources import ATS

SKIP_DOMAINS = {
    "linkedin.com", "bdjobs.com", "himalayas.app", "remotive.com", "jobicy.com", "remoteok.com", "weworkremotely.com",
    "wikipedia.org", "youtube.com", "reddit.com", "quora.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "tiktok.com", "medium.com", "coursera.org", "udemy.com", "pinterest.com", "bing.com", "duckduckgo.com", "google.com",
    "github.com", "amazon.com", "forbes.com", "hbr.org", "investopedia.com", "productplan.com", "atlassian.com",
}
JOBBY = re.compile(r"job|career|work|hire|hiring|talent|remote|vacanc|recruit|employ|naukri|chakri|placement", re.I)
ARTICLE = re.compile(r"/(blog|blogs|guides?|articles?|news|insights|resources|post)/|best-.*job-boards|top-\d+", re.I)
SEARCH_PARAMS = ("q", "query", "keywords", "keyword", "search", "k", "kw", "term", "title", "position")


def _queries(cfg) -> list[tuple[str, str]]:
    terms = cfg["search_terms"][:4]
    q = []
    for t in terms:
        q += [(f"{t} jobs Bangladesh", "board"), (f"remote {t} jobs", "board"),
              (f'site:boards.greenhouse.io "{t}"', "ats"), (f'site:jobs.lever.co "{t}"', "ats"),
              (f'site:jobs.ashbyhq.com "{t}"', "ats")]
    q += [("best job boards for product managers remote", "board"), ("tech job portal Bangladesh", "board"),
          ("entry level product manager job board", "board"), ("remote product jobs Asia timezone", "board"),
          ("startup jobs Bangladesh product", "board")]
    return q


def _template(url: str) -> str:
    """Turn a search-results URL into a {q} template so every search term can be run through it."""
    p = urlparse(url)
    params = parse_qsl(p.query, keep_blank_values=True)
    if not any(k.lower() in SEARCH_PARAMS for k, _ in params):
        return url
    new = [(k, "{q}" if k.lower() in SEARCH_PARAMS else v) for k, v in params]
    return urlunparse(p._replace(query=urlencode(new, safe="{}")))


def _connected() -> tuple[set, set]:
    domains, boards = set(), set()
    for s in db.rows("SELECT url, config FROM sources WHERE url IS NOT NULL"):
        domains.add(urlparse(s["url"]).netloc.replace("www.", ""))
        m = re.search(r'"board":\s*"([^"]+)"', s["config"] or "")
        if m:
            boards.add(m.group(1).lower())
    return domains, boards


def discover(log, set_progress) -> int:
    from ddgs import DDGS
    cfg = load_config()
    queries = _queries(cfg)
    domains, boards = _connected()
    new = 0
    ddgs = DDGS()
    for i, (q, _kind) in enumerate(queries, 1):
        set_progress(i - 1, len(queries))
        log(f"Web search {i}/{len(queries)}: {q}")
        try:
            results = ddgs.text(q, max_results=10) or []
        except Exception as e:
            log(f"  search failed: {e}")
            time.sleep(3)
            continue
        for r in results:
            href, title, body = r.get("href", ""), r.get("title", ""), r.get("body", "")
            host = urlparse(href).netloc.lower().replace("www.", "")
            if not host or "aclick" in href or any(host == d or host.endswith("." + d) for d in SKIP_DOMAINS):
                continue
            ats = next(((k, m.group(1)) for k, rx in ATS if (m := re.search(rx, href, re.I))), None)
            if ats:
                kind, board = ats
                if board.lower() in boards or board.lower() in ("embed", "v1", "vacancies") or "demo" in board.lower():
                    continue
                canon = {"greenhouse": f"https://boards.greenhouse.io/{board}", "lever": f"https://jobs.lever.co/{board}",
                         "ashby": f"https://jobs.ashbyhq.com/{board}", "workable": f"https://apply.workable.com/{board}",
                         "smartrecruiters": f"https://careers.smartrecruiters.com/{board}"}[kind]
                name = f"{board.replace('-', ' ').title()} – company job board ({kind.title()})"
                snippet = f"Found hiring for: {title}. {body}"[:400]
                key_sql, key = "url=?", canon
                url, skind = canon, "company"
            else:
                if host in domains or ARTICLE.search(href) or re.match(r"(the )?(best|top \d+)\b", title, re.I) or not (JOBBY.search(host) or JOBBY.search(urlparse(href).path) or "jobs" in title.lower()):
                    continue
                url, skind, name, snippet = _template(href), "board", title[:120], body[:400]
                key_sql, key = "domain=?", host
            old = db.one(f"SELECT id FROM suggestions WHERE {key_sql}", (key,))
            if old:
                db.run("UPDATE suggestions SET hits=hits+1 WHERE id=?", (old["id"],))
            else:
                db.run("INSERT OR IGNORE INTO suggestions(url,domain,title,snippet,kind,query,found_on) VALUES(?,?,?,?,?,?,?)",
                       (url, host, name, snippet, skind, q, db.now()))
                new += 1
        time.sleep(1.5)
    set_progress(len(queries), len(queries))
    log(f"Web search finished: {new} new website suggestion(s)")
    return new
