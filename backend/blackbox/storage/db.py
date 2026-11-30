"""SQLite connection, initialisation and schema upgrades."""

import logging
import sqlite3
from pathlib import Path

log = logging.getLogger("blackbox.storage")

SCHEMA_VERSION = 1
SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def get_connection(db_path, check_same_thread=True):
    """Open a connection with the settings every part of the app should use."""
    conn = sqlite3.connect(db_path, timeout=5, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    """Create the file if needed, enable WAL, and bring the schema up to SCHEMA_VERSION."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        # WAL lets the API read while the monitor writes.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = conn.execute("SELECT version FROM schema_version").fetchone()
        current = row[0] if row else None

        if current is None or current < 1:
            # Version 0 (Phase 1) had no data tables, so upgrading is just creating them.
            conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
            log.info("Schema created", extra={"data": {"from": current, "to": SCHEMA_VERSION}})
        elif current > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema v{current} is newer than this code (v{SCHEMA_VERSION})"
            )
        conn.commit()
        log.info("Database ready", extra={"data": {"path": str(db_path)}})
    finally:
        conn.close()


def check_db(db_path):
    """Return (ok, detail) for the health endpoint. Never raises."""
    try:
        conn = get_connection(db_path)
        try:
            version = conn.execute("SELECT version FROM schema_version").fetchone()[0]
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()
        return True, {"schema_version": version, "journal_mode": mode}
    except (sqlite3.Error, TypeError) as exc:
        log.error("Database check failed", extra={"data": {"error": str(exc)}})
        return False, {"error": "database unavailable"}
