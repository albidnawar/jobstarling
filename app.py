"""
Job Finder portal - run this and open http://127.0.0.1:8765

    .venv\\Scripts\\python app.py        (or double-click start_portal.bat)

Background scraping runs on each source's schedule while this window stays open.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import webbrowser
from datetime import datetime, timedelta

from flask import Flask, jsonify, request, send_file, send_from_directory

from jobfinder import ROOT, db, runner
from jobfinder.profile import (SKILLS, clean_terms, get_profile, insights, job_tips, load_config, save_config,
                               set_cv, update_skills)
from jobfinder.sources import detect

HOST, PORT = "127.0.0.1", int(os.environ.get("JF_PORT", 8765))  # the Chrome extension expects 8765
app = Flask(__name__, static_folder=str(ROOT / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
logging.getLogger("werkzeug").setLevel(logging.WARNING)

JOB_LIST_COLS = ("id,url,title,company,location,mode,eligible,source,posted,exp_years,score,why,matched,missing,status,"
                 "applied_on,notes,first_seen,last_seen,hiring,hiring_note,checked_on,"
                 "(length(coalesce(description,''))>0) AS has_desc")
EDITABLE_SETTINGS = {"search_terms": list, "min_score": int, "hours_old": int, "results_per_search": int,
                     "experience_years": float, "scheduler_enabled": bool, "discover_every_hours": int,
                     "title_core_keywords": list, "title_adjacent_keywords": list, "title_exclude_keywords": list,
                     "drop_remote_jobs_not_open_to_bangladesh": bool, "fetch_descriptions": bool}


def bad(msg, code=400):
    return jsonify({"error": msg}), code


ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


@app.before_request
def guard():
    """Only this computer's browser tabs and Chrome extensions may use the API.

    - The Host check blocks DNS-rebinding attacks (a website pointing its own domain at 127.0.0.1).
    - The Origin check blocks other websites from changing data with cross-site POSTs.
    Reads by other websites are already blocked by the browser's same-origin policy (no CORS headers are sent).
    """
    if request.host not in ALLOWED_HOSTS:
        return bad("Forbidden host", 403)
    origin = request.headers.get("Origin")
    if request.method not in ("GET", "HEAD") and origin:
        if origin not in {f"http://{h}" for h in ALLOWED_HOSTS} and not origin.startswith("chrome-extension://"):
            return bad("Forbidden origin", 403)


@app.get("/")
def index():
    return send_from_directory(ROOT / "static", "index.html")


# --------------------------------------------------------------------------- jobs
@app.get("/api/jobs")
def jobs():
    rows = db.rows(f"SELECT {JOB_LIST_COLS} FROM jobs WHERE score>0 ORDER BY score DESC")
    cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
    for r in rows:
        r["is_new"] = (r["first_seen"] or "") >= cutoff
        r["matched"] = json.loads(r["matched"] or "[]")
        r["missing"] = json.loads(r["missing"] or "[]")
    return jsonify({"jobs": rows, "min_score": load_config()["min_score"]})


@app.get("/api/jobs/<int:jid>")
def job_detail(jid):
    j = db.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not j:
        return bad("not found", 404)
    j["tips"] = job_tips(j)
    j["matched"] = json.loads(j["matched"] or "[]")
    j["missing"] = json.loads(j["missing"] or "[]")
    j["ai"] = db.get_kv(f"ai:{jid}")
    return jsonify(j)


@app.post("/api/jobs/<int:jid>")
def job_update(jid):
    data = request.get_json(force=True)
    j = db.one("SELECT status, applied_on FROM jobs WHERE id=?", (jid,))
    if not j:
        return bad("not found", 404)
    status = data.get("status", j["status"])
    applied = data.get("applied_on", j["applied_on"])
    if status in ("Applied", "Interview", "Offer") and not applied:
        applied = datetime.now().date().isoformat()
    db.run("UPDATE jobs SET status=?, applied_on=?, notes=COALESCE(?, notes) WHERE id=?",
           (status, applied, data.get("notes"), jid))
    if "hiring" in data:  # marked by hand from the job panel
        from jobfinder import liveness
        h = data["hiring"] if data["hiring"] in ("open", "closed") else None
        liveness.save(jid, h, {"open": "you marked it as still hiring", "closed": "you marked it as closed"}.get(h, "not checked yet"))
    return jsonify({"ok": True, "status": status, "applied_on": applied})


@app.post("/api/jobs/<int:jid>/check")
def job_check(jid):
    from jobfinder import liveness
    return jsonify(liveness.check_job(jid))


@app.post("/api/check")
def check_now():
    """Check matching jobs that haven't been checked in the last 6 hours (up to 150, best scores first)."""
    from jobfinder import liveness
    if runner.STATE["running"]:
        return bad("A search is running. Try again when it finishes.", 409)
    ids = liveness.due_ids(150, max_age_hours=6)
    if not ids:
        return jsonify({"ok": True, "started": False, "message": "Every checkable job was checked in the last 6 hours"})
    started = liveness.start(ids, busy=lambda: runner.STATE["running"])
    return jsonify({"ok": True, "started": started, "count": len(ids),
                    "message": f"Checking {len(ids)} job(s)" if started else "A check is already running"})


@app.post("/api/jobs/<int:jid>/ai")
def job_ai(jid):
    from jobfinder.ai import tailor
    j = db.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not j:
        return bad("not found", 404)
    return jsonify(tailor(j, get_profile()["cv_text"], refresh=bool(request.args.get("refresh"))))


# --------------------------------------------------------------------------- sources
@app.get("/api/sources")
def sources():
    rows = db.rows("SELECT * FROM sources ORDER BY kind<>'builtin', id")
    nxt = {n["id"]: n["next"] for n in runner.next_runs()}
    for r in rows:
        r["next_run"] = nxt.get(r["id"])
        r["total_jobs"] = (db.one("SELECT COUNT(*) n FROM jobs WHERE source_id=? AND score>=?",
                                  (r["id"], load_config()["min_score"])) or {}).get("n", 0)
    return jsonify(rows)


@app.post("/api/sources/test")
def source_test():
    from jobfinder.profile import title_passes
    from jobfinder.sources import fetch_custom
    url = (request.get_json(force=True).get("url") or "").strip()
    if not url:
        return bad("Enter a URL")
    try:
        d = detect(url)
        src = {"id": 0, "kind": d["kind"], "name": d["name"], "url": d["url"], "config": json.dumps({"board": d.get("board", "")})}
        cfg = load_config()
        if d["kind"] == "search":
            cfg = {**cfg, "search_terms": cfg["search_terms"][:1]}
        found = fetch_custom(src, cfg, lambda m: None)
    except Exception as e:
        return bad(f"Could not read this site: {e}")
    fit = [j for j in found if title_passes(j["title"])]
    return jsonify({**d, "found": len(found), "fit": len(fit), "sample": [j["title"] for j in (fit or found)[:8]]})


@app.post("/api/sources")
def source_add():
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return bad("Enter a URL")
    try:
        d = detect(url)
    except Exception as e:
        return bad(str(e))
    if db.one("SELECT id FROM sources WHERE url=?", (d["url"],)):
        return bad("This website is already connected")
    sid = db.run("INSERT INTO sources(name,kind,url,config,enabled,interval_min,added_on) VALUES(?,?,?,?,1,?,?)",
                 (data.get("name") or d["name"], d["kind"], d["url"], json.dumps({"board": d.get("board", "")}),
                  max(15, int(data.get("interval_min") or 180)), db.now()))
    if data.get("suggestion_id"):
        db.run("UPDATE suggestions SET state='connected' WHERE id=?", (data["suggestion_id"],))
    if data.get("run_now", True):
        runner.start_scrape([sid], "new source")
    return jsonify({"ok": True, "id": sid})


@app.patch("/api/sources/<int:sid>")
def source_edit(sid):
    data = request.get_json(force=True)
    if "enabled" in data:
        db.run("UPDATE sources SET enabled=? WHERE id=?", (int(bool(data["enabled"])), sid))
    if "interval_min" in data:
        db.run("UPDATE sources SET interval_min=? WHERE id=?", (max(15, int(data["interval_min"])), sid))
    if data.get("name"):
        db.run("UPDATE sources SET name=? WHERE id=?", (data["name"][:80], sid))
    return jsonify({"ok": True})


@app.delete("/api/sources/<int:sid>")
def source_delete(sid):
    s = db.one("SELECT kind FROM sources WHERE id=?", (sid,))
    if not s:
        return bad("not found", 404)
    if s["kind"] == "builtin":
        return bad("Built-in sources can be turned off but not deleted")
    db.run("DELETE FROM sources WHERE id=?", (sid,))
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- runs & progress
@app.get("/api/state")
def state():
    return jsonify(runner.snapshot())


@app.post("/api/run")
def run_now():
    ids = (request.get_json(silent=True) or {}).get("source_ids")
    if not runner.start_scrape(ids, "manual"):
        return bad("A run is already in progress", 409)
    return jsonify({"ok": True})


@app.get("/api/runs")
def runs():
    return jsonify(db.rows("SELECT * FROM runs ORDER BY id DESC LIMIT 200"))


# --------------------------------------------------------------------------- discovery
@app.get("/api/suggestions")
def suggestions():
    return jsonify({"items": db.rows("SELECT * FROM suggestions WHERE state='new' ORDER BY kind, hits DESC, id DESC"),
                    "last_discover": db.get_kv("last_discover"), "every_hours": load_config().get("discover_every_hours", 0)})


@app.post("/api/discover")
def discover_now():
    if not runner.start_discover("manual"):
        return bad("A run is already in progress", 409)
    return jsonify({"ok": True})


@app.post("/api/suggestions/<int:sid>/dismiss")
def suggestion_dismiss(sid):
    db.run("UPDATE suggestions SET state='dismissed' WHERE id=?", (sid,))
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- profile / CV / settings
@app.get("/api/profile")
def profile():
    p = get_profile()
    cfg = load_config()
    return jsonify({"cv_file": p["cv_file"], "cv_uploaded": p["cv_uploaded"], "cv_chars": len(p["cv_text"]),
                    "skills": p["skills"], "detected_skills": p["detected_skills"], "extra_skills": p["extra_skills"],
                    "removed_skills": p["removed_skills"], "all_skills": sorted(SKILLS),
                    "settings": {k: cfg.get(k) for k in EDITABLE_SETTINGS}})


@app.post("/api/cv")
def cv_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return bad("Choose a file")
    if not f.filename.lower().endswith((".pdf", ".docx", ".txt")):
        return bad("Upload a PDF, DOCX or TXT file")
    try:
        set_cv(f.filename.replace("/", "_").replace("\\", "_"), f.read())
    except Exception as e:
        return bad(str(e))
    n = runner.rescore_all()
    return jsonify({"ok": True, "rescored": n})


@app.post("/api/skills")
def skills_update():
    data = request.get_json(force=True)
    update_skills(data.get("extra", []), data.get("removed", []))
    return jsonify({"ok": True, "rescored": runner.rescore_all()})


@app.post("/api/settings")
def settings_update():
    data = request.get_json(force=True)
    upd = {}
    for k, typ in EDITABLE_SETTINGS.items():
        if k in data:
            v = data[k]
            if typ is list:
                v = clean_terms(v if isinstance(v, list) else str(v).split(","))
            else:
                v = typ(v)
            upd[k] = v
    save_config(upd)
    return jsonify({"ok": True, "rescored": runner.rescore_all()})


@app.get("/api/insights")
def get_insights():
    rows = db.rows("SELECT title, matched, missing, exp_years, (length(coalesce(description,''))>0) AS has_desc "
                   "FROM jobs WHERE score>=?", (load_config()["min_score"],))
    return jsonify(insights(rows))


@app.get("/api/export")
def export():
    from jobfinder.export import export_excel
    from jobfinder import EXCEL_PATH
    try:
        path = export_excel()
    except PermissionError:
        tmp = EXCEL_PATH.with_name("Job_Matches_download.xlsx")
        path = export_excel(tmp)
    return send_file(path, as_attachment=True, download_name="Job_Matches.xlsx")


# --------------------------------------------------------------------------- Chrome extension
@app.get("/api/autofill/profile")
def autofill_profile():
    from jobfinder.applyprofile import get_application_profile
    return jsonify(get_application_profile())


@app.post("/api/autofill/profile")
def autofill_profile_save():
    from jobfinder.applyprofile import save_application_profile
    return jsonify(save_application_profile(request.get_json(force=True).get("values", {})))


@app.get("/api/cv/file")
def cv_file():
    from jobfinder import CV_DIR
    name = get_profile()["cv_file"]
    path = (CV_DIR / name) if name else None
    if not path or not path.is_file() or path.resolve().parent != CV_DIR.resolve():
        return bad("No CV uploaded", 404)
    return send_file(path, download_name=name)


@app.get("/api/photo/file")
def photo_file():
    from jobfinder import CV_DIR
    from jobfinder.applyprofile import PHOTO_FILE, photo_info
    if not photo_info():
        return bad("No photo uploaded", 404)
    return send_file(CV_DIR / PHOTO_FILE, mimetype="image/jpeg", max_age=0)


@app.post("/api/photo")
def photo_upload():
    from jobfinder.applyprofile import set_photo
    f = request.files.get("file")
    if not f or not f.filename:
        return bad("Choose an image")
    try:
        return jsonify({"ok": True, "photo": set_photo(f.read())})
    except Exception as e:
        return bad(f"Couldn't read that image: {e}")


def _find_job(url: str):
    """Match a page URL to a saved job: same site and path (or the page is below it, e.g. /apply), ignoring "www.",
    and the page carries the saved link's query values (Indeed adds &from=… to ?jk=…)."""
    from urllib.parse import parse_qsl, urlparse
    from jobfinder.sources import clean_url

    def parts(x):
        p = urlparse(clean_url(x))
        return p.netloc.lower().removeprefix("www."), p.path.rstrip("/").lower(), set(parse_qsl(p.query))
    if not clean_url(url):
        return None
    host, path, query = parts(url)
    for j in db.rows("SELECT id,url,title,company,score,status,applied_on FROM jobs"):
        if not j["url"]:
            continue
        jh, jp, jq = parts(j["url"])
        if jh == host and (path == jp or path.startswith(jp + "/")) and jq <= query:
            return j
    return None


@app.get("/api/autofill/lookup")
def autofill_lookup():
    return jsonify({"job": _find_job(request.args.get("url", ""))})


@app.post("/api/autofill/hiring")
def autofill_hiring():
    """The Chrome extension saw a job page in your browser and reports whether it is still taking applications."""
    from jobfinder import liveness
    d = request.get_json(force=True)
    job = _find_job(d.get("url", ""))
    state = d.get("state") if d.get("state") in ("open", "closed") else None
    if not job or not state:
        return jsonify({"ok": True, "matched": False})
    note = (d.get("note") or ("no longer accepting applications" if state == "closed" else "the posting is live"))[:120]
    liveness.save(job["id"], state, note + " (seen in Chrome)")
    return jsonify({"ok": True, "matched": True, "id": job["id"]})


@app.post("/api/autofill/cover")
def autofill_cover():
    from jobfinder.ai import cover_letter
    from jobfinder.applyprofile import get_application_profile, template_cover_letter
    d = request.get_json(force=True)
    title, company = (d.get("title") or "").strip()[:200], (d.get("company") or "").strip()[:200]
    job = _find_job(d.get("url", ""))
    if job:
        title, company = title or job["title"], company or job["company"]
    if d.get("ai", True):
        desc = d.get("text") or ""
        if job and len(desc) < 500:
            desc = (db.one("SELECT description FROM jobs WHERE id=?", (job["id"],)) or {}).get("description") or desc
        r = cover_letter(get_profile()["cv_text"], title, company, d.get("url", ""), desc)
        if r["ok"]:
            return jsonify({"ok": True, "text": r["text"], "ai": True})
        if not r.get("setup"):
            return jsonify({"ok": False, "text": r["text"]})
    return jsonify({"ok": True, "ai": False,
                    "text": template_cover_letter(get_application_profile()["values"], title, company)})


@app.post("/api/autofill/applied")
def autofill_applied():
    """Called by the extension after you submit: mark the job as Applied (adds it if the portal didn't have it)."""
    from jobfinder.profile import score_job
    from jobfinder.runner import dedupe_key
    from jobfinder.sources import clean_url
    d = request.get_json(force=True)
    today = datetime.now().date().isoformat()
    job = _find_job(d.get("url", ""))
    if job:
        db.run("UPDATE jobs SET status='Applied', applied_on=COALESCE(applied_on, ?) WHERE id=?", (today, job["id"]))
        return jsonify({"ok": True, "id": job["id"], "added": False})
    title, company = (d.get("title") or "Untitled job")[:200], (d.get("company") or "")[:200]
    sc = score_job({"title": title, "company": company, "location": "", "description": (d.get("text") or "")[:20000]}) or {}
    jid = db.run("""INSERT OR IGNORE INTO jobs(url,dedupe_key,title,company,location,mode,eligible,source,posted,description,
                    exp_years,score,why,matched,missing,status,applied_on,first_seen,last_seen)
                    VALUES(?,?,?,?,'','','Check','Chrome extension',?,?,?,?,?,?,?,'Applied',?,?,?)""",
                 (clean_url(d.get("url", "")), dedupe_key(title, company), title, company, today, (d.get("text") or "")[:20000],
                  sc.get("exp_years"), max(sc.get("score", 0), load_config()["min_score"]),
                  sc.get("why") or "added from the Chrome extension", sc.get("matched", "[]"), sc.get("missing", "[]"),
                  today, db.now(), db.now()))
    return jsonify({"ok": True, "id": jid, "added": True})


def main():
    runner.init()
    if not os.environ.get("JF_NO_SCHEDULER"):  # set for test instances sharing the database
        runner.start_scheduler()
    url = f"http://{HOST}:{PORT}"
    print(f"\n  Job Finder portal running at {url}\n  Keep this window open; close it to stop scraping.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host=HOST, port=PORT, debug=False, threaded=True)


if __name__ == "__main__":
    main()
