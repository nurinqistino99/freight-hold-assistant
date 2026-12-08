"""Part 7: the app's own database (SQLite, data/app.db, ignored by git).

We never touch the legacy SQL Server. This database only holds what our app adds:
users, Telegram chat links, tickets, edits and the audit log.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from config import settings

DB_PATH = settings.data_dir / "app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('ops', 'supervisor', 'admin')),
    email TEXT,                       -- for review reminders (staff address, not a customer's)
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_links (   -- which Telegram chat belongs to which customer (party)
    chat_id TEXT PRIMARY KEY,
    party_id TEXT NOT NULL,
    linked_by TEXT NOT NULL,
    linked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY,
    update_id INTEGER UNIQUE,         -- Telegram update id: the same message can never make two tickets
    chat_id TEXT NOT NULL,
    party_id TEXT,                    -- set only when the chat is linked by an admin
    raw_text TEXT NOT NULL,           -- what the customer wrote (staff only, never sent to the AI)
    masked_text TEXT NOT NULL,        -- the same after the privacy gateway (what the AI may see)
    job_no TEXT,
    status TEXT NOT NULL,             -- NEW, PENDING_REVIEW, MANUAL_REPLY, APPROVED, SENT, REJECTED, CLOSED
    assigned_to TEXT,
    draft_text TEXT,
    draft_sources TEXT,               -- JSON list of citations
    manual_reason TEXT,
    final_text TEXT,
    approved_by TEXT,
    approved_at TEXT,
    sent_at TEXT,
    send_attempts INTEGER NOT NULL DEFAULT 0,
    reminder_sent_at TEXT,
    prompt_version TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket_edits (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    username TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    ticket_id INTEGER,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS settings_kv (key TEXT PRIMARY KEY, value TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")      # web app and Telegram worker can work at the same time
    return db


@contextmanager
def transaction():
    db = connect()
    try:
        yield db
        db.commit()
    finally:
        db.close()


def init() -> None:
    with transaction() as db:
        db.executescript(SCHEMA)


def audit(db, username: str, action: str, ticket_id: int | None = None, detail: str = "") -> None:
    """Who did what, when. Never stores a customer's personal data in 'detail'."""
    db.execute("INSERT INTO audit (at, username, action, ticket_id, detail) VALUES (?, ?, ?, ?, ?)",
               (now(), username, action, ticket_id, detail[:300]))