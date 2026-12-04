"""Small SQLite store: scholarships seen, posts made, settings, source health."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from typing import Any

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS scholarships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE,
    name TEXT,
    source_url TEXT,
    data_json TEXT,
    deadline TEXT,
    status TEXT,
    first_seen TEXT,
    last_seen TEXT,
    last_posted TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scholarship_id INTEGER,
    created_at TEXT,
    template TEXT,
    poster_path TEXT,
    caption TEXT,
    poster_json TEXT,
    status TEXT DEFAULT 'pending',   -- pending | approved | scheduled | published | skipped
    fb_post_id TEXT,
    scheduled_for TEXT
);
CREATE TABLE IF NOT EXISTS sources_state (
    url TEXT PRIMARY KEY,
    last_fetched TEXT,
    last_status TEXT,
    fail_count INTEGER DEFAULT 0,
    content_hash TEXT
);
CREATE TABLE IF NOT EXISTS backlog (
    url TEXT PRIMARY KEY,
    title TEXT,
    kind TEXT,                       -- scholarship | phd | programme
    source TEXT,
    origin TEXT,                     -- source | listing | catalogue | search | admin
    priority INTEGER DEFAULT 3,
    status TEXT DEFAULT 'new',       -- new | done | rejected | failed
    discovered_at TEXT,
    done_at TEXT,
    tries INTEGER DEFAULT 0,
    note TEXT
);
CREATE TABLE IF NOT EXISTS topics_used (
    topic TEXT PRIMARY KEY,
    used_at TEXT
);
CREATE TABLE IF NOT EXISTS page_cache (
    url TEXT PRIMARY KEY,
    title TEXT,
    text TEXT,
    saved_at TEXT
);
CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT
);
"""


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(settings.db_path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(posts)")}
    if "kind" not in cols:
        con.execute("ALTER TABLE posts ADD COLUMN kind TEXT")
        con.execute("ALTER TABLE posts ADD COLUMN warnings TEXT")
    if "tg_file_id" not in cols:
        con.execute("ALTER TABLE posts ADD COLUMN tg_file_id TEXT")
    return con


def now() -> str:
    return datetime.now(settings.timezone).isoformat(timespec="seconds")


def make_key(name: str, provider: str = "") -> str:
    s = f"{name}|{provider}".lower()
    return re.sub(r"[^a-z0-9|]+", "", s)[:200]


# ---------- key/value settings ----------
def kv_get(k: str, default: str | None = None) -> str | None:
    with connect() as con:
        row = con.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return row["v"] if row else default


def kv_set(k: str, v: str) -> None:
    with connect() as con:
        con.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))


# ---------- scholarships ----------
def upsert_scholarship(data: dict[str, Any], source_url: str) -> int:
    key = make_key(data.get("name", ""), data.get("provider", ""))
    ts = now()
    with connect() as con:
        row = con.execute("SELECT id FROM scholarships WHERE key=?", (key,)).fetchone()
        if row:
            con.execute(
                "UPDATE scholarships SET data_json=?, deadline=?, status=?, last_seen=?, source_url=? WHERE id=?",
                (json.dumps(data, ensure_ascii=False), data.get("deadline_iso") or None,
                 data.get("status"), ts, source_url, row["id"]),
            )
            return row["id"]
        cur = con.execute(
            "INSERT INTO scholarships(key,name,source_url,data_json,deadline,status,first_seen,last_seen)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (key, data.get("name"), source_url, json.dumps(data, ensure_ascii=False),
             data.get("deadline_iso") or None, data.get("status"), ts, ts),
        )
        return int(cur.lastrowid)


def recently_posted(key_name: str, provider: str, days: int) -> bool:
    key = make_key(key_name, provider)
    with connect() as con:
        row = con.execute("SELECT last_posted FROM scholarships WHERE key=?", (key,)).fetchone()
    if not row or not row["last_posted"]:
        return False
    last = datetime.fromisoformat(row["last_posted"])
    return (datetime.now(settings.timezone) - last).days < days


def mark_posted(scholarship_id: int) -> None:
    with connect() as con:
        con.execute("UPDATE scholarships SET last_posted=? WHERE id=?", (now(), scholarship_id))


def get_scholarship(sid: int) -> dict[str, Any] | None:
    with connect() as con:
        row = con.execute("SELECT * FROM scholarships WHERE id=?", (sid,)).fetchone()
    if not row:
        return None
    d = json.loads(row["data_json"])
    d["_id"] = row["id"]
    d["_source_url"] = row["source_url"]
    return d


# ---------- posts ----------
def create_post(scholarship_id: int | None, template: str, poster_path: str, caption: str, poster: dict,
                kind: str = "scholarship", warnings: str = "") -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO posts(scholarship_id,created_at,template,poster_path,caption,poster_json,kind,warnings)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (scholarship_id, now(), template, poster_path, caption, json.dumps(poster, ensure_ascii=False),
             kind, warnings),
        )
        return int(cur.lastrowid)


def get_post(pid: int) -> sqlite3.Row | None:
    with connect() as con:
        return con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()


def update_post(pid: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with connect() as con:
        con.execute(f"UPDATE posts SET {cols} WHERE id=?", (*fields.values(), pid))


def posts_by_status(*statuses: str) -> list[sqlite3.Row]:
    q = ",".join("?" * len(statuses))
    with connect() as con:
        return con.execute(f"SELECT * FROM posts WHERE status IN ({q}) ORDER BY id", statuses).fetchall()


def scheduled_times() -> list[str]:
    with connect() as con:
        rows = con.execute("SELECT scheduled_for FROM posts WHERE status='scheduled' AND scheduled_for IS NOT NULL").fetchall()
    return [r["scheduled_for"] for r in rows]


def last_templates(n: int = 6) -> list[str]:
    with connect() as con:
        rows = con.execute("SELECT template FROM posts ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [r["template"] for r in rows]


# ---------- source health ----------
def source_state(url: str) -> sqlite3.Row | None:
    with connect() as con:
        return con.execute("SELECT * FROM sources_state WHERE url=?", (url,)).fetchone()


def record_fetch(url: str, ok: bool, content_hash: str | None = None, status: str = "") -> None:
    with connect() as con:
        row = con.execute("SELECT fail_count FROM sources_state WHERE url=?", (url,)).fetchone()
        fails = 0 if ok else ((row["fail_count"] if row else 0) + 1)
        con.execute(
            "INSERT INTO sources_state(url,last_fetched,last_status,fail_count,content_hash) VALUES(?,?,?,?,?)"
            " ON CONFLICT(url) DO UPDATE SET last_fetched=excluded.last_fetched, last_status=excluded.last_status,"
            " fail_count=excluded.fail_count, content_hash=COALESCE(excluded.content_hash, sources_state.content_hash)",
            (url, now(), status or ("ok" if ok else "error"), fails, content_hash),
        )


# ---------- backlog of opportunities to read ----------
def backlog_add(url: str, title: str, kind: str, source: str, origin: str, priority: int = 3) -> bool:
    """Add a URL to read later. Returns True if it is new."""
    with connect() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO backlog(url,title,kind,source,origin,priority,discovered_at) VALUES(?,?,?,?,?,?,?)",
            (url, title[:300], kind, source, origin, priority, now()),
        )
        return cur.rowcount > 0


def backlog_requeue_page(url: str, title: str, kind: str, source: str, priority: int, cooldown_days: int) -> None:
    """Programme pages from sources.yaml come back into the queue after the cooldown."""
    with connect() as con:
        row = con.execute("SELECT status, done_at FROM backlog WHERE url=?", (url,)).fetchone()
        if row is None:
            con.execute("INSERT INTO backlog(url,title,kind,source,origin,priority,discovered_at) VALUES(?,?,?,?,?,?,?)",
                        (url, title, kind, source, "source", priority, now()))
        elif row["status"] in ("done", "rejected", "failed") and row["done_at"]:
            age = (datetime.now(settings.timezone) - datetime.fromisoformat(row["done_at"])).days
            if age >= cooldown_days:
                con.execute("UPDATE backlog SET status='new', tries=0 WHERE url=?", (url,))


def backlog_take(kinds: tuple[str, ...], n: int) -> list[sqlite3.Row]:
    q = ",".join("?" * len(kinds))
    with connect() as con:
        return con.execute(
            f"SELECT * FROM backlog WHERE status='new' AND kind IN ({q}) AND tries < 3 "
            "ORDER BY priority DESC, CASE origin WHEN 'admin' THEN 0 WHEN 'search' THEN 1 ELSE 2 END, "
            "discovered_at ASC LIMIT ?", (*kinds, n)).fetchall()


def backlog_mark(url: str, status: str, note: str = "") -> None:
    with connect() as con:
        con.execute("UPDATE backlog SET status=?, note=?, done_at=?, tries=tries+1 WHERE url=?",
                    (status, note[:300], now(), url))


def backlog_counts() -> dict[str, int]:
    with connect() as con:
        rows = con.execute("SELECT kind, status, COUNT(*) c FROM backlog GROUP BY kind, status").fetchall()
    return {f"{r['kind']}:{r['status']}": r["c"] for r in rows}


# ---------- evergreen topics ----------
def topic_last_used(topic: str) -> str | None:
    with connect() as con:
        row = con.execute("SELECT used_at FROM topics_used WHERE topic=?", (topic,)).fetchone()
    return row["used_at"] if row else None


def topic_mark(topic: str) -> None:
    with connect() as con:
        con.execute("INSERT INTO topics_used(topic,used_at) VALUES(?,?) ON CONFLICT(topic) DO UPDATE SET used_at=excluded.used_at",
                    (topic, now()))


def upcoming_deadlines(today_iso: str, until_iso: str, limit: int = 8) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute("SELECT id, name, source_url, data_json, deadline FROM scholarships "
                           "WHERE deadline IS NOT NULL AND deadline >= ? AND deadline <= ? ORDER BY deadline LIMIT ?",
                           (today_iso, until_iso, limit)).fetchall()
    out = []
    for r in rows:
        d = json.loads(r["data_json"])
        d["_source_url"] = r["source_url"]
        out.append(d)
    return out


# ---------------------------------------------------------------- page text read by the search service
def cache_put(url: str, title: str, text: str) -> None:
    with connect() as con:
        con.execute("INSERT INTO page_cache(url,title,text,saved_at) VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
                    "title=excluded.title, text=excluded.text, saved_at=excluded.saved_at", (url, title, text[:60000], now()))


def cache_get(url: str, max_age_days: int = 10) -> tuple[str, str] | None:
    with connect() as con:
        row = con.execute("SELECT title, text, saved_at FROM page_cache WHERE url=?", (url,)).fetchone()
        con.execute("DELETE FROM page_cache WHERE saved_at < ?", (_days_ago(30),))
    if not row or row[2] < _days_ago(max_age_days):
        return None
    return row[0] or "", row[1] or ""


def _days_ago(n: int) -> str:
    from datetime import timedelta
    return (datetime.now(settings.timezone) - timedelta(days=n)).isoformat(timespec="seconds")
