"""SQLite storage: jobs, sources, run history, website suggestions, key/value settings."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

from . import DB_PATH

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE NOT NULL,
    dedupe_key TEXT,
    title TEXT, company TEXT, location TEXT, mode TEXT, eligible TEXT,
    source TEXT, source_id INTEGER, posted TEXT, description TEXT,
    exp_years INTEGER, score INTEGER, why TEXT, matched TEXT, missing TEXT,
    status TEXT DEFAULT 'Not Applied', applied_on TEXT, notes TEXT,
    first_seen TEXT, last_seen TEXT
);
CREATE INDEX IF NOT EXISTS ix_jobs_key ON jobs(dedupe_key);
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE,              -- builtin key, or NULL for custom sites
    name TEXT NOT NULL,
    kind TEXT NOT NULL,           -- builtin | greenhouse | lever | ashby | workable | smartrecruiters | rss | jsonld | links | search
    url TEXT, config TEXT,
    enabled INTEGER DEFAULT 1,
    interval_min INTEGER DEFAULT 240,
    last_run TEXT, last_count INTEGER, last_added INTEGER, last_error TEXT,
    added_on TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started TEXT, finished TEXT, trigger TEXT,
    source_id INTEGER, source_name TEXT, fetched INTEGER, matched INTEGER, added INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE, domain TEXT, title TEXT, snippet TEXT, kind TEXT,
    query TEXT, hits INTEGER DEFAULT 1, found_on TEXT, state TEXT DEFAULT 'new'  -- new | connected | dismissed
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


_conn = None


@contextmanager
def cursor():
    global _conn
    with _lock:
        if _conn is None:
            _conn = _connect()
            _conn.executescript(SCHEMA)
            cols = {r[1] for r in _conn.execute("PRAGMA table_info(jobs)")}
            for col in ("hiring", "hiring_note", "checked_on"):  # hiring: open | closed | NULL (not known)
                if col not in cols:
                    _conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")
            _conn.commit()
        cur = _conn.cursor()
        try:
            yield cur
            _conn.commit()
        except Exception:
            _conn.rollback()
            raise


def rows(sql: str, params=()) -> list[dict]:
    with cursor() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def one(sql: str, params=()) -> dict | None:
    with cursor() as c:
        r = c.execute(sql, params).fetchone()
        return dict(r) if r else None


def run(sql: str, params=()) -> int:
    with cursor() as c:
        c.execute(sql, params)
        return c.lastrowid


def get_kv(key: str, default=None):
    r = one("SELECT value FROM kv WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_kv(key: str, value) -> None:
    run("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")
