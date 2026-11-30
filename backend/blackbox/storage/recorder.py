"""All database writes. Only one Recorder (owned by the monitor) writes to SQLite.

Phase 3 provides the storage operations for incidents (create, update, close,
pin history). Phase 4's detector decides WHEN to call them.
"""

import json
import logging
import threading
import time
from datetime import datetime, timedelta

from blackbox.models import SOURCES
from blackbox.storage import retention
from blackbox.storage.db import get_connection

log = logging.getLogger("blackbox.storage.recorder")


def _shift(iso_ts, seconds):
    return (datetime.fromisoformat(iso_ts) + timedelta(seconds=seconds)).isoformat(
        timespec="milliseconds")


class Recorder:
    """Owns the only write connection. Real and simulated incidents are tracked
    separately, so a simulation can run while real monitoring continues."""

    def __init__(self, db_path, retention_cfg):
        self.retention_cfg = retention_cfg
        self._conn = get_connection(db_path, check_same_thread=False)
        self._lock = threading.RLock()
        self._last_prune = None  # None = clean up on the first cycle after start-up
        # Per source: the incident new rows are linked to, and (after it closes)
        # the timestamp until which rows still belong to its recovery.
        self._open = {source: None for source in SOURCES}
        self._post_until = {source: None for source in SOURCES}

    def close(self):
        with self._lock:
            self._conn.close()

    def linked_incident(self, source):
        return self._open[source]

    # ---------- measurements + events ----------
    def record_cycle(self, measurements, events):
        """Store one cycle in a single transaction. Used as the monitor's sink."""
        with self._lock, self._conn:
            for m in measurements:
                self._insert_measurement(m)
            for e in events:
                self._insert_event(e)
        self.maybe_prune()

    def record_event(self, event, incident_id=None):
        with self._lock, self._conn:
            return self._insert_event(event, incident_id)

    def _link_for(self, source, ts):
        """Incident id a new row should carry (None = routine, prunable)."""
        if source not in SOURCES:
            raise ValueError(f"invalid source {source!r}")
        until = self._post_until[source]
        if until is not None and ts > until:  # recovery window is over
            self._open[source] = None
            self._post_until[source] = None
        return self._open[source]

    def _insert_measurement(self, m):
        cur = self._conn.execute(
            """INSERT INTO measurements
               (ts, probe, target, ok, status, rtt_ms, loss_pct, error, detail, source, incident_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (m.ts, m.probe, m.target, int(m.ok), m.status, m.rtt_ms, m.loss_pct, m.error,
             json.dumps(m.detail) if m.detail else None, m.source, self._link_for(m.source, m.ts)),
        )
        return cur.lastrowid

    def _insert_event(self, e, incident_id=None):
        cur = self._conn.execute(
            """INSERT INTO events (ts, type, probe, message, evidence, origin, source, incident_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (e.ts, e.type, e.probe, e.message, json.dumps(e.evidence) if e.evidence else None,
             e.origin, e.source, incident_id or self._link_for(e.source, e.ts)),
        )
        return cur.lastrowid

    # ---------- incidents (the detector decides WHEN; this does the storage) ----------
    def create_incident(self, started_at, likely_layer, severity, source="real", scenario=None):
        """Open an incident and pin everything of that source from (start - pre window) on."""
        if source not in SOURCES:
            raise ValueError(f"invalid source {source!r}")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """INSERT INTO incidents (started_at, status, likely_layer, severity, source, scenario)
                   VALUES (?, 'open', ?, ?, ?, ?)""",
                (started_at, likely_layer, severity, source, scenario),
            )
            incident_id = cur.lastrowid
            pre = _shift(started_at, -self.retention_cfg["pre_incident_s"])
            for table in ("measurements", "events"):
                self._conn.execute(
                    f"""UPDATE {table} SET incident_id = ?
                        WHERE incident_id IS NULL AND source = ? AND ts >= ?""",
                    (incident_id, source, pre))
        self._open[source] = incident_id
        self._post_until[source] = None
        log.info("Incident opened", extra={"data": {"id": incident_id, "layer": likely_layer,
                                                    "source": source}})
        return incident_id

    def update_incident(self, incident_id, **fields):
        allowed = {"likely_layer", "severity", "summary", "first_anomaly_at"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"cannot update {bad}")
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE incidents SET {sets} WHERE id = ?",
                               (*fields.values(), incident_id))

    def close_incident(self, incident_id, ended_at, source="real"):
        """Mark resolved. Rows up to ended_at + post_incident_s stay linked (recovery data)."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE incidents SET status = 'resolved', ended_at = ? WHERE id = ?",
                (ended_at, incident_id))
        if self._open[source] == incident_id:
            self._post_until[source] = _shift(ended_at, self.retention_cfg["post_incident_s"])
        log.info("Incident resolved", extra={"data": {"id": incident_id, "source": source}})

    def close_stale_incidents(self):
        """At start-up: incidents left open by a crash/stop are closed at their last data."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT id, started_at FROM incidents WHERE status = 'open'").fetchall()
            for row in rows:
                last = self._conn.execute(
                    "SELECT MAX(ts) FROM measurements WHERE incident_id = ?", (row["id"],)
                ).fetchone()[0] or row["started_at"]
                self._conn.execute(
                    "UPDATE incidents SET status = 'resolved', ended_at = ? WHERE id = ?",
                    (last, row["id"]))
                self._conn.execute(
                    """INSERT INTO events (ts, type, message, origin, source, incident_id)
                       SELECT ?, 'note', 'Monitoring stopped while this incident was open; '
                              || 'end time is the last recorded reading', 'inferred', source, id
                       FROM incidents WHERE id = ?""", (last, row["id"]))
        if rows:
            log.warning("Closed stale incidents", extra={"data": {"ids": [r["id"] for r in rows]}})
        return [r["id"] for r in rows]

    # ---------- retention ----------
    def maybe_prune(self, force=False):
        now = time.monotonic()
        if (not force and self._last_prune is not None
                and now - self._last_prune < self.retention_cfg["prune_every_s"]):
            return None
        self._last_prune = now
        with self._lock:
            result = retention.prune(self._conn, self.retention_cfg)
        log.info("Retention cleanup", extra={"data": result})
        return result
