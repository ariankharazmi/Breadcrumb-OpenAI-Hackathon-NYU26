"""The online directory: the shared record in the cloud, stored in SQLite.

Gateways and online staff devices send signed packets here. WhatsApp answers and the
coordinator map read from here. It knows nothing about radios; it only checks packets
with the same rule every radio desk uses (sync.decide).
"""
from __future__ import annotations

import sqlite3
import threading
import time

from . import config
from .packets import STATUSES, PacketError, decode
from .sync import SiteState, decide

_lock = threading.RLock()
_db: sqlite3.Connection | None = None

# Functions called with each StatusUpdate the directory accepts (the bot uses this for alerts).
listeners: list = []

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
  code TEXT PRIMARY KEY, name TEXT, kind TEXT, address TEXT,
  lat REAL, lng REAL, hours TEXT, requirements TEXT, has_radio INTEGER
);
CREATE TABLE IF NOT EXISTS site_status (
  code TEXT PRIMARY KEY, seq INTEGER, status TEXT, ts INTEGER, via TEXT, synced_at INTEGER
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, organization TEXT, address TEXT,
  date TEXT, start_time TEXT, end_time TEXT, requirements TEXT, notes TEXT,
  lat REAL, lng REAL, created_at INTEGER
);
CREATE TABLE IF NOT EXISTS sync_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER, kind TEXT, site TEXT, seq INTEGER,
  status TEXT, decision TEXT, reason TEXT, via TEXT
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER, lat REAL, lng REAL, matched INTEGER, lang TEXT
);
"""


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _db.row_factory = sqlite3.Row
        _db.executescript(SCHEMA)
    return _db


def reset() -> None:
    with _lock:
        c = db()
        for table in ("sites", "site_status", "events", "sync_log", "requests"):
            c.execute(f"DELETE FROM {table}")
        c.commit()


def add_site(code, name, kind, address, lat, lng, hours, requirements, has_radio) -> None:
    with _lock:
        db().execute(
            "INSERT OR REPLACE INTO sites VALUES (?,?,?,?,?,?,?,?,?)",
            (code, name, kind, address, lat, lng, hours, requirements, int(has_radio)),
        )
        db().commit()


def site_state(code: str) -> SiteState | None:
    row = db().execute("SELECT seq, status, ts FROM site_status WHERE code=?", (code,)).fetchone()
    return SiteState(row["seq"], row["status"], row["ts"]) if row else None


def all_states() -> dict[str, SiteState]:
    rows = db().execute("SELECT code, seq, status, ts FROM site_status").fetchall()
    return {r["code"]: SiteState(r["seq"], r["status"], r["ts"]) for r in rows}


def log(kind, site, seq, status, decision, reason, via) -> None:
    with _lock:
        db().execute(
            "INSERT INTO sync_log (at, kind, site, seq, status, decision, reason, via) VALUES (?,?,?,?,?,?,?,?)",
            (int(time.time()), kind, site, seq, status, decision, reason, via),
        )
        db().commit()


def ingest_packet(text: str, via: str) -> dict:
    """Apply one signed status packet to the directory, using the shared sync rule."""
    with _lock:
        try:
            update = decode(text)
        except PacketError as e:
            log("status", None, None, None, "rejected", str(e), via)
            return {"decision": "rejected", "reason": str(e)}
        decision, reason = decide(site_state(update.site), update)
        if decision == "applied":
            db().execute(
                "INSERT OR REPLACE INTO site_status VALUES (?,?,?,?,?,?)",
                (update.site, update.seq, update.status, update.ts, via, int(time.time())),
            )
            db().commit()
        if decision != "duplicate":
            log("status", update.site, update.seq, update.status, decision, reason, via)
        if decision == "applied":
            for listener in listeners:
                listener(update)
        return {"decision": decision, "reason": reason, "site": update.site, "seq": update.seq}


def publish_event(draft: dict) -> int:
    """A reviewed flyer becomes a scheduled event. It never changes any site's live food status."""
    with _lock:
        cur = db().execute(
            "INSERT INTO events (title, organization, address, date, start_time, end_time, requirements, notes, lat, lng, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                draft.get("title"), draft.get("organization"), draft.get("address"), draft.get("date"),
                draft.get("start_time"), draft.get("end_time"), ", ".join(draft.get("requirements") or []),
                draft.get("notes"), draft.get("lat"), draft.get("lng"), int(time.time()),
            ),
        )
        db().commit()
        log("event", None, None, None, "applied",
            "Flyer published as a scheduled event. Live food status unchanged.", "volunteer review")
        return cur.lastrowid


def is_fresh(ts: int | None, now: int | None = None) -> bool:
    if ts is None:
        return False
    return ((now or time.time()) - ts) <= config.FRESH_MINUTES * 60


def list_sites() -> list[dict]:
    now = int(time.time())
    out = []
    for r in db().execute(
        "SELECT s.*, st.seq, st.status, st.ts, st.via, st.synced_at FROM sites s LEFT JOIN site_status st ON s.code = st.code ORDER BY s.code"
    ).fetchall():
        d = dict(r)
        d["status_label"] = STATUSES.get(d["status"]) if d["status"] else None
        d["fresh"] = is_fresh(d["ts"], now)
        out.append(d)
    return out


def list_events() -> list[dict]:
    return [dict(r) for r in db().execute("SELECT * FROM events ORDER BY id DESC LIMIT 20").fetchall()]


def recent_log(n: int = 40) -> list[dict]:
    return [dict(r) for r in db().execute("SELECT * FROM sync_log ORDER BY id DESC LIMIT ?", (n,)).fetchall()]


def log_request(lat: float, lng: float, matched: bool, lang: str) -> None:
    """Privacy: no phone number, no message text, location rounded to roughly 100 m."""
    with _lock:
        db().execute(
            "INSERT INTO requests (at, lat, lng, matched, lang) VALUES (?,?,?,?,?)",
            (int(time.time()), round(lat, 3), round(lng, 3), int(matched), lang),
        )
        cutoff = int(time.time()) - config.REQUEST_RETENTION_DAYS * 86400
        db().execute("DELETE FROM requests WHERE at < ?", (cutoff,))
        db().commit()


def unmatched_requests() -> list[dict]:
    rows = db().execute("SELECT lat, lng, at FROM requests WHERE matched = 0").fetchall()
    return [dict(r) for r in rows]
