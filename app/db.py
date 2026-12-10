"""Tiny SQLite layer (no ORM). One database file per user/instance."""
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone

from . import config, storage

_lock = threading.RLock()

JOB_FIELDS = [
    "id", "created_at", "updated_at", "source", "title", "company", "company_domain", "location", "remote",
    "salary_text", "salary_annual", "job_url", "apply_url", "description", "fit_score", "why_fit", "gaps",
    "role_track", "company_type", "recipient_timezone", "target_titles", "status", "contact_name", "contact_title",
    "contact_email", "contact_linkedin", "email_confidence", "research", "problem", "solution", "smart_goal",
    "email_subject", "email_body", "followup_1", "followup_2", "followup_body", "linkedin_note", "cover_letter",
    "resume_pdf", "approved", "applied", "sent_at", "last_sent_at", "followups_sent", "first_message_id",
    "last_message_id", "reply_snippet", "notes",
]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS profile (
  id INTEGER PRIMARY KEY CHECK (id = 1), resume_filename TEXT, resume_text TEXT, resume_json TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, type TEXT, url TEXT, active INTEGER DEFAULT 1,
  run_hours TEXT DEFAULT '', notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS jobs (
  {", ".join(f"{f} {'TEXT PRIMARY KEY' if f == 'id' else 'TEXT'}" for f in JOB_FIELDS)});
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, kind TEXT, job_id TEXT, message TEXT);
"""

STATUSES = ["Qualified", "Low fit", "Ready for review", "No contact found", "AI error", "Sent", "Follow-up ready",
            "Follow-up 1 sent", "Follow-up 2 sent", "Follow-up 3 sent", "Replied", "Bounced", "Closed - no reply", "Skipped"]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _connect() -> sqlite3.Connection:
    config.ensure_dirs()
    con = sqlite3.connect(config.db_path(), timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init() -> None:
    with _lock, closing(_connect()) as con:
        con.executescript(SCHEMA)
        con.commit()
    storage.mark_db_dirty()


def query(sql: str, params=()) -> list[dict]:
    with _lock, closing(_connect()) as con:
        return [dict(r) for r in con.execute(sql, params)]


def one(sql: str, params=()) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params=()) -> int:
    with _lock, closing(_connect()) as con:
        cur = con.execute(sql, params)
        con.commit()
        storage.mark_db_dirty()
        return cur.lastrowid


def get_job(job_id: str) -> dict | None:
    return one("SELECT * FROM jobs WHERE id = ?", (job_id,))


def insert_job(job: dict) -> None:
    job = {k: v for k, v in job.items() if k in JOB_FIELDS}
    job.setdefault("created_at", now_iso())
    job["updated_at"] = now_iso()
    cols = ", ".join(job)
    marks = ", ".join("?" for _ in job)
    execute(f"INSERT OR IGNORE INTO jobs ({cols}) VALUES ({marks})", tuple(_s(v) for v in job.values()))


def update_job(job_id: str, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in JOB_FIELDS and k != "id"}
    if not fields:
        return
    fields["updated_at"] = now_iso()
    sets = ", ".join(f"{k} = ?" for k in fields)
    execute(f"UPDATE jobs SET {sets} WHERE id = ?", tuple(_s(v) for v in fields.values()) + (job_id,))


def log(kind: str, message: str, job_id: str | None = None) -> None:
    execute("INSERT INTO events (at, kind, job_id, message) VALUES (?, ?, ?, ?)", (now_iso(), kind, job_id, message[:2000]))


def _s(v):
    if v is None or isinstance(v, (str, int, float)):
        return v
    if isinstance(v, bool):
        return int(v)
    return str(v)
