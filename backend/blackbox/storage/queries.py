"""Read-only queries. Each function opens its own short connection (safe from any thread)."""

import json
import os
from contextlib import closing

from blackbox.storage.db import get_connection

MAX_LIMIT = 5000


def _rows(cur, json_cols=()):
    out = []
    for r in cur.fetchall():
        d = dict(r)
        for col in json_cols:
            if d.get(col):
                d[col] = json.loads(d[col])
        if "ok" in d:
            d["ok"] = bool(d["ok"])
        out.append(d)
    return out


def _limit(limit):
    return max(1, min(int(limit), MAX_LIMIT))


def latest_measurements(db_path):
    """Newest measurement for each probe."""
    with closing(get_connection(db_path)) as conn:
        cur = conn.execute(
            """SELECT m.* FROM measurements m
               JOIN (SELECT probe, MAX(id) AS id FROM measurements GROUP BY probe) last
               ON m.id = last.id ORDER BY m.probe""")
        return _rows(cur, ("detail",))


def measurements(db_path, since=None, until=None, probe=None, source=None, limit=1000):
    """Measurements in time order, optionally filtered."""
    sql, args = "SELECT * FROM measurements WHERE 1=1", []
    for col, op, val in (("ts", ">=", since), ("ts", "<=", until),
                         ("probe", "=", probe), ("source", "=", source)):
        if val is not None:
            sql += f" AND {col} {op} ?"
            args.append(val)
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    args.append(_limit(limit))
    with closing(get_connection(db_path)) as conn:
        return list(reversed(_rows(conn.execute(sql, args), ("detail",))))


def events(db_path, since=None, until=None, event_type=None, incident_id=None, limit=500):
    sql, args = "SELECT * FROM events WHERE 1=1", []
    for col, op, val in (("ts", ">=", since), ("ts", "<=", until),
                         ("type", "=", event_type), ("incident_id", "=", incident_id)):
        if val is not None:
            sql += f" AND {col} {op} ?"
            args.append(val)
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    args.append(_limit(limit))
    with closing(get_connection(db_path)) as conn:
        return list(reversed(_rows(conn.execute(sql, args), ("evidence",))))


def incidents(db_path, status=None, source=None, limit=100):
    sql, args = "SELECT * FROM incidents WHERE 1=1", []
    for col, val in (("status", status), ("source", source)):
        if val is not None:
            sql += f" AND {col} = ?"
            args.append(val)
    sql += " ORDER BY started_at DESC LIMIT ?"
    args.append(_limit(limit))
    with closing(get_connection(db_path)) as conn:
        return _rows(conn.execute(sql, args))


def incident(db_path, incident_id):
    """One incident with all its pinned measurements and events, or None."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["measurements"] = _rows(conn.execute(
            "SELECT * FROM measurements WHERE incident_id = ? ORDER BY ts, id", (incident_id,)),
            ("detail",))
        result["events"] = _rows(conn.execute(
            "SELECT * FROM events WHERE incident_id = ? ORDER BY ts, id", (incident_id,)),
            ("evidence",))
        return result


def stats(db_path):
    """Row counts and file size, for checking that the database stays bounded."""
    with closing(get_connection(db_path)) as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("measurements", "events", "incidents")}
        counts["pinned_measurements"] = conn.execute(
            "SELECT COUNT(*) FROM measurements WHERE incident_id IS NOT NULL").fetchone()[0]
        oldest, newest = conn.execute("SELECT MIN(ts), MAX(ts) FROM measurements").fetchone()
    size = sum(os.path.getsize(p) for p in (db_path, db_path + "-wal") if os.path.exists(p))
    return {**counts, "oldest": oldest, "newest": newest, "size_mb": round(size / 1e6, 3)}


SERIES_FIELDS = {
    "gateway": ("gateway_rtt", "gateway_ok"),
    "external_icmp": ("external_rtt", "external_ok"),
    "external_tcp": ("tcp_rtt", "tcp_ok"),
    "dns": ("dns_rtt", "dns_ok"),
}


def series(db_path, since, source="real", limit=5000):
    """One point per probe cycle (for charts). A cycle starts at its 'interface' row.

    Values are None when a probe failed or was skipped, so charts show a gap
    instead of a made-up number.
    """
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            """SELECT * FROM (SELECT id, ts, probe, ok, status, rtt_ms, loss_pct FROM measurements
                              WHERE source = ? AND ts >= ? ORDER BY id DESC LIMIT ?)
               ORDER BY id""", (source, since, _limit(limit))).fetchall()
    points, current = [], None
    for r in rows:
        if r["probe"] == "interface":
            current = {"ts": r["ts"], "interface_ok": bool(r["ok"]), "loss_pct": None}
            for rtt_key, ok_key in SERIES_FIELDS.values():
                current[rtt_key] = None
                current[ok_key] = None
            points.append(current)
            continue
        if current is None or r["probe"] not in SERIES_FIELDS:
            continue  # rows before the first cycle start in the window
        rtt_key, ok_key = SERIES_FIELDS[r["probe"]]
        if r["status"] != "skipped":
            current[ok_key] = bool(r["ok"])
        current[rtt_key] = r["rtt_ms"] if r["ok"] else None
        if r["probe"] == "external_icmp" and r["status"] != "skipped":
            current["loss_pct"] = r["loss_pct"]
    return points


def open_incident(db_path, source):
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            """SELECT * FROM incidents WHERE status = 'open' AND source = ?
               ORDER BY started_at DESC LIMIT 1""", (source,)).fetchone()
        return dict(row) if row else None


def latest_measurements_for(db_path, source):
    """Newest measurement for each probe, for one source."""
    with closing(get_connection(db_path)) as conn:
        cur = conn.execute(
            """SELECT m.* FROM measurements m
               JOIN (SELECT probe, MAX(id) AS id FROM measurements WHERE source = ?
                     GROUP BY probe) last ON m.id = last.id""", (source,))
        return {r["probe"]: r for r in _rows(cur, ("detail",))}


def incident_counts(db_path, incident_id):
    with closing(get_connection(db_path)) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE incident_id = ?",
                                (incident_id,)).fetchone()[0]
                for t in ("measurements", "events")}
