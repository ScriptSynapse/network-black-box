"""Phase 3 tests: schema, recording, pinning, retention, queries, persistence."""

import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from blackbox.models import Event, Measurement
from blackbox.storage import queries, retention
from blackbox.storage.db import SCHEMA_VERSION, get_connection, init_db
from blackbox.storage.recorder import Recorder

RET = {"routine_hours": 24, "pre_incident_s": 120, "post_incident_s": 60,
       "max_incidents": 2, "prune_every_s": 600}


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="milliseconds")


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "t.db")
    init_db(path)
    return path


@pytest.fixture
def rec(db):
    r = Recorder(db, RET)
    yield r
    r.close()


def m(probe="gateway", ok=True, ts=None, source="real"):
    return Measurement(probe=probe, ok=ok, target="192.168.1.1", rtt_ms=4.2 if ok else None,
                       ts=ts or ago(seconds=0), source=source)


def test_schema_created_and_versioned(db):
    with get_connection(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = conn.execute("SELECT version FROM schema_version").fetchone()[0]
    assert {"measurements", "events", "incidents"} <= tables
    assert version == SCHEMA_VERSION


def test_init_upgrades_phase1_database(tmp_path):
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_version VALUES (0)")
    conn.commit()
    conn.close()
    init_db(path)
    assert queries.stats(path)["measurements"] == 0


def test_record_cycle_and_query_back(rec, db):
    rec.record_cycle([m(), m("dns")], [Event(type="state_change", message="ssid changed")])
    rows = queries.measurements(db)
    assert [r["probe"] for r in rows] == ["gateway", "dns"]
    assert rows[0]["ok"] is True and rows[0]["source"] == "real"
    assert queries.events(db)[0]["message"] == "ssid changed"


def test_invalid_source_is_rejected(rec):
    with pytest.raises(ValueError):
        rec.record_cycle([m(source="fake")], [])


def test_database_constraint_blocks_bad_rows(db):
    with get_connection(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO measurements (ts, probe, ok, source) VALUES ('x','wifi',1,'real')")


def test_filters_and_latest(rec, db):
    rec.record_cycle([m(ts=ago(minutes=10)), m(ts=ago(minutes=1), ok=False)], [])
    assert len(queries.measurements(db, since=ago(minutes=5))) == 1
    assert queries.latest_measurements(db)[0]["ok"] is False


def test_incident_pins_pre_window_only(rec, db):
    rec.record_cycle([m(ts=ago(minutes=10))], [])   # outside the 2-minute window
    rec.record_cycle([m(ts=ago(seconds=60))], [])   # inside
    rec.record_cycle([m(ts=ago(seconds=30), source="simulated")], [])  # other source
    incident_id = rec.create_incident(ago(seconds=0), "gateway", "failure")
    rec.record_cycle([m(ok=False)], [])             # during the incident -> linked
    detail = queries.incident(db, incident_id)
    assert len(detail["measurements"]) == 2
    assert all(row["source"] == "real" for row in detail["measurements"])


def test_post_window_keeps_linking_then_stops(rec, db):
    """Rows up to ended_at + 60 s belong to the incident (recovery); later rows are routine."""
    incident_id = rec.create_incident(ago(seconds=200), "dns", "failure")
    rec.close_incident(incident_id, ago(seconds=180))
    rec.record_cycle([m(ts=ago(seconds=150))], [])  # 30 s after the end: recovery data
    rec.record_cycle([m(ts=ago(seconds=60))], [])   # 120 s after the end: routine
    assert len(queries.incident(db, incident_id)["measurements"]) == 1
    assert queries.incidents(db)[0]["status"] == "resolved"
    assert rec.linked_incident("real") is None


def test_real_and_simulated_incidents_are_separate(rec, db):
    real_id = rec.create_incident(ago(seconds=10), "gateway", "failure", source="real")
    sim_id = rec.create_incident(ago(seconds=10), "dns", "failure", source="simulated",
                                 scenario="dns_failure")
    rec.record_cycle([m(source="real"), m(source="simulated")], [])
    assert [r["source"] for r in queries.incident(db, real_id)["measurements"]] == ["real"]
    assert [r["source"] for r in queries.incident(db, sim_id)["measurements"]] == ["simulated"]


def test_stale_open_incident_is_closed_at_startup(rec, db):
    incident_id = rec.create_incident(ago(seconds=30), "gateway", "failure")
    rec.record_cycle([m(ok=False, ts=ago(seconds=20))], [])
    restarted = Recorder(db, RET)  # simulate an app restart
    assert restarted.close_stale_incidents() == [incident_id]
    restarted.close()
    detail = queries.incident(db, incident_id)
    assert detail["status"] == "resolved" and detail["ended_at"] is not None
    assert detail["events"][-1]["type"] == "note"


def test_prune_deletes_old_routine_rows_but_keeps_pinned(rec, db):
    with get_connection(db) as conn:  # an old row that belongs to an incident
        conn.execute("""INSERT INTO incidents (started_at, status, likely_layer, severity, source)
                        VALUES (?, 'resolved', 'gateway', 'failure', 'real')""", (ago(hours=30),))
        conn.execute("""INSERT INTO measurements (ts, probe, ok, source, incident_id)
                        VALUES (?, 'gateway', 0, 'real', 1)""", (ago(hours=30),))
    rec._last_prune = time.monotonic()  # a cleanup "just ran", so record_cycle will not prune
    rec.record_cycle([m(ts=ago(hours=30)), m(ts=ago(hours=1))], [])
    removed = rec.maybe_prune(force=True)
    assert removed["measurements"] == 1
    assert queries.stats(db)["measurements"] == 2
    assert queries.stats(db)["pinned_measurements"] == 1


def test_first_cycle_after_startup_always_cleans_up(rec, db, monkeypatch):
    # Laptop on for hours (Windows) or seconds (fresh VM): same result either way.
    for uptime in (2.0, 50_000.0):
        rec._last_prune = None
        monkeypatch.setattr("blackbox.storage.recorder.time.monotonic", lambda: uptime)
        rec.record_cycle([m(ts=ago(hours=30))], [])
        assert queries.stats(db)["measurements"] == 0


def test_cleanup_waits_for_interval(rec, db, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("blackbox.storage.recorder.time.monotonic", lambda: clock[0])
    rec.record_cycle([], [])                      # first cycle: cleanup runs
    rec.record_cycle([m(ts=ago(hours=30))], [])   # 0 s later: no cleanup yet
    assert queries.stats(db)["measurements"] == 1
    clock[0] += 601
    rec.record_cycle([], [])                      # interval passed: cleanup runs
    assert queries.stats(db)["measurements"] == 0


def test_incident_cap_removes_oldest_with_its_data(rec, db):
    ids = []
    for hours in (3, 2, 1):
        i = rec.create_incident(ago(hours=hours), "gateway", "failure")
        rec.record_cycle([m(ok=False, ts=ago(hours=hours))], [])
        rec.close_incident(i, ago(hours=hours))
        ids.append(i)
    with get_connection(db) as conn:
        retention.prune(conn, RET)
    remaining = [row["id"] for row in queries.incidents(db)]
    assert remaining == [ids[2], ids[1]]
    assert queries.incident(db, ids[0]) is None


def test_data_survives_restart(db):
    r1 = Recorder(db, RET)
    r1.record_cycle([m()], [])
    r1.close()
    r2 = Recorder(db, RET)
    r2.record_cycle([m()], [])
    r2.close()
    assert queries.stats(db)["measurements"] == 2


def test_query_limit_is_capped(rec, db):
    rec.record_cycle([m() for _ in range(5)], [])
    assert len(queries.measurements(db, limit=2)) == 2
    assert len(queries.measurements(db, limit=10**9)) == 5
