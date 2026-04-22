import sqlite3
import os

DB_PATH = os.getenv("DB_PATH", "/data/warden.db")


def get_conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id          TEXT PRIMARY KEY,
            project_id  TEXT NOT NULL,
            environment_id TEXT NOT NULL,
            severity    TEXT NOT NULL,
            signal      TEXT NOT NULL,
            context     TEXT NOT NULL,
            timestamp   TEXT NOT NULL,
            status      TEXT NOT NULL DEFAULT 'pending',
            decision    TEXT,
            created_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS approvals (
            id          TEXT PRIMARY KEY,
            event_id    TEXT NOT NULL REFERENCES events(id),
            action      TEXT NOT NULL,
            status      TEXT NOT NULL DEFAULT 'pending',
            created_at  TEXT NOT NULL,
            resolved_at TEXT,
            feedback    TEXT
        );
        """)
