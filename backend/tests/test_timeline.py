"""Phase 5 + 8 tests: reconstruction from the database, simulation repeatability and separation."""

from datetime import datetime, timedelta, timezone

import pytest

from blackbox.config import load_config
from blackbox.models import Measurement
from blackbox.pipeline import Pipeline
from blackbox.reconstruction.timeline import IncidentNotFound, build_timeline
from blackbox.simulation.runner import run_simulation
from blackbox.simulation.simulator import UnknownScenario
from blackbox.storage import queries
from blackbox.storage.db import init_db
from blackbox.storage.recorder import Recorder

START = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg["database"]["path"] = str(tmp_path / "t.db")
    init_db(cfg["database"]["path"])
    return cfg


def simulate(config, scenario="demo_outage", **kw):
    ids = run_simulation(config, scenario, **kw)
    assert len(ids) == 1
    return build_timeline(config["database"]["path"], ids[0], config["detection"])


def test_demo_timeline_tells_the_story_in_order(config):
    tl = simulate(config)
    measured = [s["message"] for s in tl["sequence"] if s["origin"] == "measured"]
    order = [next(i for i, msg in enumerate(measured) if key in msg)
             for key in ("Gateway latency rose", "Packet loss", "DNS lookups failing",
                         "stopped responding")]
    assert order == sorted(order)
    assert tl["classification"]["likely_layer"] == "gateway"
    assert tl["classification"]["label"] == "inferred"
    assert [s["step"] for s in tl["sequence"]] == list(range(1, len(tl["sequence"]) + 1))


def test_earliest_anomaly_comes_before_incident_start(config):
    tl = simulate(config)
    a = tl["earliest_anomaly"]
    assert a and a["ts"] <= tl["incident"]["started_at"] and a["lead_time_s"] >= 0
    assert a["label"] == "simulated"


def test_recovery_and_summary(config):
    tl = simulate(config, "dns_failure")
    assert tl["recovery"]["duration_s"] > 0
    assert any("DNS lookups succeeding" in s["message"] for s in tl["recovery"]["steps"])
    assert tl["summary"].startswith("[SIMULATED: dns_failure]")
    stored = queries.incident(config["database"]["path"], tl["incident"]["id"])
    assert stored["summary"] == tl["summary"]  # pipeline saved it at close


def test_frames_are_chronological_and_cover_before_during_after(config):
    tl = simulate(config)
    frames = tl["frames"]
    assert [f["ts"] for f in frames] == sorted(f["ts"] for f in frames)
    assert {f["phase"] for f in frames} == {"before", "during", "after"}
    assert all(set(f["probes"]) == {"interface", "gateway", "external_icmp", "external_tcp", "dns"}
               for f in frames)
    assert all(f["label"] == "simulated" for f in frames)


def test_simulation_is_repeatable(config, tmp_path):
    first = simulate(config)
    other = dict(config, database={"path": str(tmp_path / "second.db")})
    init_db(other["database"]["path"])
    second = simulate(other)

    def shape(tl):
        return [(s["offset_s"], s["message"]) for s in tl["sequence"]]
    assert shape(first) == shape(second)


def test_every_simulated_row_is_labelled(config):
    tl = simulate(config)
    assert {e["label"] for e in tl["events"]} == {"simulated"}
    db = config["database"]["path"]
    assert {m["source"] for m in queries.measurements(db, limit=5000)} == {"simulated"}


def test_simulation_never_touches_real_data_or_real_incidents(config):
    db = config["database"]["path"]
    rec = Recorder(db, config["retention"])
    now = datetime.now(timezone.utc)
    real = Measurement(probe="gateway", ok=True, rtt_ms=4.0, source="real",
                       ts=(now - timedelta(seconds=30)).isoformat(timespec="milliseconds"))
    rec.record_cycle([real], [])
    run_simulation(config, "gateway_failure", recorder=rec)
    rec.close()
    real_rows = queries.measurements(db, source="real")
    assert len(real_rows) == 1 and real_rows[0]["incident_id"] is None
    assert queries.incidents(db, source="real") == []


def test_unknown_scenario_is_rejected(config):
    with pytest.raises(UnknownScenario):
        run_simulation(config, "meteor_strike")


def test_missing_incident(config):
    with pytest.raises(IncidentNotFound):
        build_timeline(config["database"]["path"], 999, config["detection"])


def test_real_incident_labels_are_measured_and_inferred(config):
    """A 'real' stream through the same pipeline: labels must not say simulated."""
    db = config["database"]["path"]
    rec = Recorder(db, config["retention"])
    pipe = Pipeline(rec, config["detection"], db, source="real")
    for i in range(12):
        t = (START + timedelta(seconds=5 * i)).isoformat(timespec="milliseconds")
        dns_ok = not 2 <= i <= 6
        pipe.on_cycle([
            Measurement(probe="interface", ok=True, ts=t),
            Measurement(probe="gateway", ok=True, rtt_ms=4.0, ts=t),
            Measurement(probe="external_icmp", ok=True, rtt_ms=30.0, loss_pct=0.0, ts=t),
            Measurement(probe="external_tcp", ok=True, rtt_ms=40.0, ts=t),
            Measurement(probe="dns", ok=dns_ok, rtt_ms=8.0 if dns_ok else None, ts=t),
        ], [])
    rec.close()
    tl = build_timeline(db, pipe.incident_ids[0], config["detection"])
    assert tl["data_source"] == "real"
    assert {e["label"] for e in tl["events"]} == {"measured", "inferred"}
    assert tl["classification"]["likely_layer"] == "dns"
    assert not tl["summary"].startswith("[SIMULATED")


def test_replay_frames_contain_every_event_exactly_once_in_order(config):
    """Phase 9: the replay is built from recorded data only, nothing added or lost."""
    tl = simulate(config)
    frame_event_ids = [e["id"] for f in tl["frames"] for e in f["events"]]
    assert sorted(frame_event_ids) == sorted(e["id"] for e in tl["events"])
    assert len(frame_event_ids) == len(set(frame_event_ids))
    for f in tl["frames"]:
        nxt = tl["frames"][f["index"] + 1]["ts"] if f["index"] + 1 < len(tl["frames"]) else None
        assert all(f["ts"] <= e["ts"] and (nxt is None or e["ts"] < nxt) for e in f["events"])
