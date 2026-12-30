"""Runs scrapes and website discovery in the background, tracks live progress, and schedules runs."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timedelta

from . import EXCEL_PATH, ROOT, db
from .profile import get_profile, load_config, score_job, set_cv
from .sources import BUILTIN, fetch_custom

log = logging.getLogger("jobfinder")
for noisy in ("JobSpy", "jobspy", "urllib3", "primp", "ddgs"):
    logging.getLogger(noisy).setLevel(logging.ERROR)

_state_lock = threading.Lock()
_run_lock = threading.Lock()
STATE = {"running": False, "kind": None, "trigger": "", "started": None, "current": None, "detail": "",
         "steps": [], "done": 0, "total": 0, "log": deque(maxlen=300), "last_finished": None, "last_summary": ""}


def _log(msg: str) -> None:
    line = f"{datetime.now():%H:%M:%S}  {msg}"
    with _state_lock:
        STATE["log"].append(line)
    log.info(msg)


def snapshot() -> dict:
    with _state_lock:
        s = dict(STATE)
        s["log"] = list(STATE["log"])[-120:]
        s["steps"] = [dict(x) for x in STATE["steps"]]
    s["scheduler_enabled"] = load_config().get("scheduler_enabled", True)
    s["next_runs"] = next_runs()
    from .liveness import snapshot as hiring_snapshot
    s["check"] = hiring_snapshot()
    return s


# --------------------------------------------------------------------------- setup
def dedupe_key(title, company) -> str:
    norm = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    return norm(title) + "|" + norm(company)


def init() -> None:
    """Seed built-in sources, import the earlier Excel results and the CV on first start."""
    existing = {r["key"] for r in db.rows("SELECT key FROM sources WHERE key IS NOT NULL")}
    for key, (name, _fn, interval, enabled, conf) in BUILTIN.items():
        if key not in existing:
            db.run("INSERT INTO sources(key,name,kind,config,enabled,interval_min,added_on) VALUES(?,?,?,?,?,?,?)",
                   (key, name, "builtin", json.dumps(conf), int(enabled), interval, db.now()))
    if not db.one("SELECT id FROM jobs LIMIT 1") and EXCEL_PATH.exists():
        n = import_excel()
        if n:
            db.run("UPDATE sources SET last_run=? WHERE kind='builtin' AND enabled=1", (db.now(),))
            _log(f"Imported {n} jobs from {EXCEL_PATH.name}")
    _link_orphan_jobs()
    if not get_profile()["cv_text"]:
        for pdf in sorted(ROOT.glob("*.pdf")):
            if re.search(r"cv|resume|résumé", pdf.name, re.I):
                try:
                    set_cv(pdf.name, pdf.read_bytes())
                    _log(f"Loaded CV from {pdf.name}")
                    rescore_all()
                except Exception as e:
                    _log(f"Could not read {pdf.name}: {e}")
                break
    rescore_all()  # skill rules or settings may have changed since the last start


def _link_orphan_jobs() -> None:
    """Jobs imported from Excel carry only a source label: attach them to the matching built-in source."""
    ids = {r["key"]: r["id"] for r in db.rows("SELECT id, key FROM sources WHERE key IS NOT NULL")}
    label = {"Bdjobs": "bdjobs", "Himalayas": "himalayas", "Remotive": "remotive", "Jobicy": "jobicy",
             "RemoteOK": "remoteok", "We Work Remotely": "weworkremotely", "Indeed": "indeed", "Bayt": "bayt_gulf",
             "Google Jobs": "google_jobs"}
    for j in db.rows("SELECT id, source, location, mode FROM jobs WHERE source_id IS NULL"):
        key = label.get(j["source"])
        if j["source"] == "LinkedIn":
            key = "linkedin_bangladesh" if re.search(r"bangladesh|dhaka", j["location"] or "", re.I) else "linkedin_remote"
        if key in ids:
            db.run("UPDATE jobs SET source_id=? WHERE id=?", (ids[key], j["id"]))


def import_excel() -> int:
    from openpyxl import load_workbook
    ws = load_workbook(EXCEL_PATH, read_only=True)["Jobs"]
    it = ws.iter_rows(values_only=True)
    hdr = list(next(it))
    n = 0
    for row in it:
        r = dict(zip(hdr, row))
        url = r.get("Job Link")
        if not url:
            continue
        exp = re.match(r"(\d+)", str(r.get("Exp. Asked") or ""))
        db.run("""INSERT OR IGNORE INTO jobs(url,dedupe_key,title,company,location,mode,eligible,source,posted,description,
                  exp_years,score,why,matched,missing,status,applied_on,notes,first_seen,last_seen)
                  VALUES(?,?,?,?,?,?,?,?,?,'',?,?,?,'[]','[]',?,?,?,?,?)""",
               (url, dedupe_key(r.get("Job Title"), r.get("Company")), r.get("Job Title"), r.get("Company"), r.get("Location"),
                r.get("Mode"), r.get("Open to BD?"), r.get("Source"), str(r.get("Posted") or "")[:10],
                int(exp.group(1)) if exp else None, r.get("Score") or 0, r.get("Why it matches"),
                r.get("Status") or "Not Applied", r.get("Applied On"), r.get("Notes"),
                str(r.get("First Seen") or db.now())[:10] + "T00:00:00", db.now()))
        n += 1
    return n


# --------------------------------------------------------------------------- scraping
def _save_jobs(jobs: list[dict], src: dict, profile: dict, min_score: int) -> tuple[int, int]:
    matched = added = 0
    now = db.now()
    for j in jobs:
        if not j.get("url") or not j.get("title"):
            continue
        sc = score_job(j, profile)
        if sc is None:
            continue
        matched += 1
        key = dedupe_key(j["title"], j["company"])
        old = db.one("SELECT id, description FROM jobs WHERE url=? OR dedupe_key=?", (j["url"], key))
        if old:
            if j["description"] and not old["description"]:  # we now have a description: rescore
                db.run("UPDATE jobs SET description=?, score=?, exp_years=?, why=?, matched=?, missing=?, last_seen=? WHERE id=?",
                       (j["description"], sc["score"], sc["exp_years"], sc["why"], sc["matched"], sc["missing"], now, old["id"]))
            else:
                db.run("UPDATE jobs SET last_seen=? WHERE id=?", (now, old["id"]))
            continue
        db.run("""INSERT INTO jobs(url,dedupe_key,title,company,location,mode,eligible,source,source_id,posted,description,
                  exp_years,score,why,matched,missing,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (j["url"], key, j["title"], j["company"], j["location"],
                j["mode"] or ("Remote" if "remote" in j["location"].lower() else "On-site/Hybrid"),
                j["eligible"] or ("Yes" if re.search(r"bangladesh|dhaka", j["location"], re.I) else "Check"),
                j["source"], src["id"], j["posted"], j["description"], sc["exp_years"], sc["score"], sc["why"],
                sc["matched"], sc["missing"], now, now))
        if sc["score"] >= min_score:
            added += 1
    return matched, added


def _run_sources(source_ids: list[int], trigger: str) -> None:
    cfg, profile = load_config(), get_profile()
    srcs = [db.one("SELECT * FROM sources WHERE id=?", (i,)) for i in source_ids]
    srcs = [s for s in srcs if s]
    with _state_lock:
        STATE.update(running=True, kind="scrape", trigger=trigger, started=db.now(), done=0, total=len(srcs), detail="",
                     steps=[{"id": s["id"], "name": s["name"], "state": "queued", "count": None, "added": None,
                             "secs": None, "error": None} for s in srcs])
    _log(f"Scrape started ({trigger}): {len(srcs)} source(s)")
    tot_added = 0
    for idx, src in enumerate(srcs):
        step = STATE["steps"][idx]
        with _state_lock:
            STATE["current"] = src["name"]; STATE["detail"] = "starting"; step["state"] = "running"
        t0, started = time.time(), db.now()

        def progress(msg, _name=src["name"]):
            with _state_lock:
                STATE["detail"] = msg
            _log(f"{_name}: {msg}")

        err, fetched, matched, added = None, 0, 0, 0
        try:
            conf = json.loads(src.get("config") or "{}")
            jobs = BUILTIN[src["key"]][1](cfg, conf, progress) if src["kind"] == "builtin" else fetch_custom(src, cfg, progress)
            fetched = len(jobs)
            progress(f"fetched {fetched}, scoring against your CV")
            matched, added = _save_jobs(jobs, src, profile, cfg["min_score"])
        except Exception as e:  # one broken source must not stop the others
            err = f"{type(e).__name__}: {e}"[:300]
            log.debug(traceback.format_exc())
        secs = round(time.time() - t0)
        tot_added += added
        db.run("UPDATE sources SET last_run=?, last_count=?, last_added=?, last_error=? WHERE id=?",
               (db.now(), fetched, added, err, src["id"]))
        db.run("INSERT INTO runs(started,finished,trigger,source_id,source_name,fetched,matched,added,error) VALUES(?,?,?,?,?,?,?,?,?)",
               (started, db.now(), trigger, src["id"], src["name"], fetched, matched, added, err))
        with _state_lock:
            step.update(state="error" if err else "done", count=fetched, added=added, secs=secs, error=err)
            STATE["done"] = idx + 1
        _log(f"{src['name']}: " + (f"FAILED - {err}" if err else f"{fetched} fetched, {matched} fit, {added} new"))
    try:
        from .export import export_excel
        export_excel()
    except PermissionError:
        _log(f"{EXCEL_PATH.name} is open in Excel, so it was not updated. Close it and the next run will update it.")
    except Exception as e:
        _log(f"Excel export failed: {e}")
    summary = f"{tot_added} new matching job(s) from {len(srcs)} source(s)"
    _log(f"Scrape finished: {summary}")
    with _state_lock:
        STATE.update(running=False, current=None, detail="", last_finished=db.now(), last_summary=summary)


def start(target, args, kind) -> bool:
    if not _run_lock.acquire(blocking=False):
        return False
    with _state_lock:  # mark busy immediately so a second click is refused
        STATE.update(running=True, kind=kind)

    def wrapper():
        try:
            target(*args)
        except Exception as e:
            _log(f"{kind} failed: {e}")
        finally:
            with _state_lock:
                STATE.update(running=False, current=None, detail="")
            _run_lock.release()
    threading.Thread(target=wrapper, daemon=True, name=kind).start()
    return True


def start_scrape(source_ids: list[int] | None = None, trigger="manual") -> bool:
    if not source_ids:
        source_ids = [s["id"] for s in db.rows("SELECT id FROM sources WHERE enabled=1 ORDER BY id")]
    return start(_run_sources, (source_ids, trigger), "scrape")


def start_discover(trigger="manual") -> bool:
    from .discover import discover

    def go():
        with _state_lock:
            STATE.update(kind="discover", trigger=trigger, started=db.now(), steps=[], done=0, total=0,
                         current="Searching the web for job sites", detail="")
        n = discover(_log, lambda d, t: STATE.update(done=d, total=t))
        db.set_kv("last_discover", db.now())
        with _state_lock:
            STATE.update(last_finished=db.now(), last_summary=f"Web search found {n} new website suggestion(s)")
    return start(go, (), "discover")


def rescore_all() -> int:
    profile = get_profile()
    n = 0
    for j in db.rows("SELECT id,title,company,location,mode,eligible,description FROM jobs"):
        sc = score_job(j, profile)
        if sc is None:
            db.run("UPDATE jobs SET score=0, why='no longer matches your filters' WHERE id=?", (j["id"],))
        else:
            db.run("UPDATE jobs SET score=?, exp_years=?, why=?, matched=?, missing=? WHERE id=?",
                   (sc["score"], sc["exp_years"], sc["why"], sc["matched"], sc["missing"], j["id"]))
        n += 1
    return n


# --------------------------------------------------------------------------- scheduler
def due_sources() -> list[int]:
    now = datetime.now()
    due = []
    for s in db.rows("SELECT id,last_run,interval_min FROM sources WHERE enabled=1 ORDER BY id"):
        if not s["last_run"] or now - datetime.fromisoformat(s["last_run"]) >= timedelta(minutes=max(15, s["interval_min"] or 240)):
            due.append(s["id"])
    return due


def next_runs() -> list[dict]:
    out = []
    for s in db.rows("SELECT id,name,last_run,interval_min FROM sources WHERE enabled=1"):
        nxt = (datetime.fromisoformat(s["last_run"]) + timedelta(minutes=max(15, s["interval_min"] or 240))) if s["last_run"] else datetime.now()
        out.append({"id": s["id"], "name": s["name"], "next": nxt.isoformat(timespec="seconds")})
    return sorted(out, key=lambda x: x["next"])


def scheduler_loop() -> None:
    time.sleep(10)
    while True:
        try:
            cfg = load_config()
            if cfg.get("scheduler_enabled", True) and not STATE["running"]:
                due = due_sources()
                if due:
                    start_scrape(due, "schedule")
                else:
                    hrs = cfg.get("discover_every_hours") or 0
                    last = db.get_kv("last_discover")
                    if hrs and (not last or datetime.now() - datetime.fromisoformat(last) >= timedelta(hours=hrs)):
                        start_discover("schedule")
                    else:
                        _maybe_check_hiring()
        except Exception as e:
            _log(f"Scheduler error: {e}")
        time.sleep(20)


def _maybe_check_hiring() -> None:
    """Every 30 minutes, check up to 40 matching jobs (best first) that haven't been checked in the last day."""
    from . import liveness
    last = db.get_kv("last_hiring_check")
    if last and datetime.now() - datetime.fromisoformat(last) < timedelta(minutes=30):
        return
    ids = liveness.due_ids(40)
    if ids:
        liveness.start(ids, busy=lambda: STATE["running"])
    else:
        db.set_kv("last_hiring_check", db.now())


def start_scheduler() -> None:
    threading.Thread(target=scheduler_loop, daemon=True, name="scheduler").start()
