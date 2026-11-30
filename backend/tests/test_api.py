"""Phase 6 tests: every endpoint, input validation, consistent JSON, simulation control."""

import pytest

from blackbox import create_app
from blackbox.config import load_config


@pytest.fixture
def app(tmp_path):
    config = load_config()
    config["database"]["path"] = str(tmp_path / "api.db")
    config["logging"]["file"] = str(tmp_path / "api.log")
    return create_app(config)


@pytest.fixture
def client(app):
    return app.test_client()


def run_sim(app, client, scenario="dns_failure"):
    res = client.post("/api/simulation/start", json={"scenario": scenario, "realtime": False})
    assert res.status_code == 202
    app.extensions["simulation"].wait(10)
    return app.extensions["simulation"].status()["incident_ids"]


def ok(res, code=200):
    body = res.get_json()
    assert res.status_code == code, body
    assert body["ok"] is True
    return body["data"]


def err(res, code, error_code):
    body = res.get_json()
    assert res.status_code == code, body
    assert body["ok"] is False and body["error"]["code"] == error_code
    return body["error"]["message"]


def test_status_with_no_data_is_unknown(client):
    data = ok(client.get("/api/status"))
    assert data["state"] == "unknown" and data["source"] == "real"
    assert set(data["probes"]) == {"interface", "gateway", "external_icmp", "external_tcp", "dns"}


def test_simulation_list(client):
    data = ok(client.get("/api/simulation"))
    names = [s["name"] for s in data["scenarios"]]
    assert "demo_outage" in names and data["status"]["running"] is False


def test_full_flow_simulate_then_read_everything(app, client):
    ids = run_sim(app, client)
    assert len(ids) == 1
    incident_id = ids[0]

    incidents = ok(client.get("/api/incidents?source=simulated"))
    assert incidents[0]["id"] == incident_id and incidents[0]["likely_layer"] == "dns"
    assert ok(client.get("/api/incidents?source=real")) == []

    detail = ok(client.get(f"/api/incidents/{incident_id}"))
    assert detail["counts"]["measurements"] > 0 and "measurements" not in detail

    tl = ok(client.get(f"/api/incidents/{incident_id}/timeline"))
    assert tl["sequence"] and "frames" not in tl and tl["data_source"] == "simulated"

    replay = ok(client.get(f"/api/incidents/{incident_id}/replay"))
    assert len(replay["frames"]) > 5

    series = ok(client.get("/api/measurements/series?source=simulated&minutes=60"))
    assert series["points"] and series["incidents"][0]["id"] == incident_id
    assert any(p["dns_ok"] is False and p["dns_rtt"] is None for p in series["points"])

    events = ok(client.get("/api/events?source=simulated"))
    assert events[0]["ts"] >= events[-1]["ts"]  # newest first

    raw = ok(client.get("/api/measurements?probe=dns&source=simulated&minutes=60&limit=5"))
    assert len(raw) == 5 and {m["probe"] for m in raw} == {"dns"}


@pytest.mark.parametrize("url", [
    "/api/measurements?minutes=0",
    "/api/measurements?minutes=abc",
    "/api/measurements?probe=wifi",
    "/api/measurements?limit=999999",
    "/api/events?type=explosion",
    "/api/incidents?status=maybe",
    "/api/status?source=fake",
])
def test_bad_query_parameters_return_400(client, url):
    err(client.get(url), 400, "invalid_parameter")


def test_missing_incident_is_404(client):
    for path in ("", "/timeline", "/replay"):
        err(client.get(f"/api/incidents/9999{path}"), 404, "not_found")


def test_simulation_start_requires_json(client):
    msg = err(client.post("/api/simulation/start", data="scenario=demo_outage",
                          content_type="application/x-www-form-urlencoded"),
              400, "invalid_parameter")
    assert "JSON" in msg


@pytest.mark.parametrize("body", [
    {}, {"scenario": "meteor_strike"}, {"scenario": "dns_failure", "interval_s": 60},
    {"scenario": "dns_failure", "realtime": "perhaps"},
])
def test_simulation_start_validates_body(client, body):
    err(client.post("/api/simulation/start", json=body), 400, "invalid_parameter")


def test_only_one_simulation_at_a_time(app, client):
    ok(client.post("/api/simulation/start",
                   json={"scenario": "demo_outage", "realtime": True, "interval_s": 1}), 202)
    try:
        err(client.post("/api/simulation/start", json={"scenario": "dns_failure"}), 409, "conflict")
        assert ok(client.get("/api/simulation"))["status"]["running"] is True
    finally:
        ok(client.post("/api/simulation/stop", json={}))
        app.extensions["simulation"].wait(5)
    status = ok(client.get("/api/simulation"))["status"]
    assert status["running"] is False and status["stopped"] is True


def test_errors_do_not_leak_internals(app, client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret path C:/Users/someone")
    monkeypatch.setattr("blackbox.storage.queries.incidents", boom)
    message = err(client.get("/api/incidents"), 500, "internal_error")
    assert "secret" not in message
