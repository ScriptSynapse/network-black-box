"""REST API. Every response: {"ok": true, "data": ...} or {"ok": false, "error": {...}}.
Full endpoint documentation: backend/API.md
"""

from datetime import datetime, timezone

from flask import Blueprint, current_app, request

from blackbox import __version__
from blackbox.api.responses import error, success
from blackbox.api.validation import (
    InvalidParameter, bool_param, choice_param, int_param, number_param, since_minutes,
)
from blackbox.models import EVENT_TYPES, PROBES, SOURCES
from blackbox.reconstruction.timeline import IncidentNotFound, build_timeline
from blackbox.simulation.controller import SimulationBusy
from blackbox.simulation.simulator import UnknownScenario
from blackbox.storage import queries
from blackbox.storage.db import check_db

api = Blueprint("api", __name__, url_prefix="/api")


@api.errorhandler(InvalidParameter)
def _invalid(exc):
    return error("invalid_parameter", str(exc), 400)


def _cfg():
    return current_app.config["BLACKBOX"]


def _db():
    return _cfg()["database"]["path"]


def _engine():
    return current_app.extensions.get("monitor")


def _sim():
    return current_app.extensions["simulation"]


def _source():
    return choice_param(request.args, "source", SOURCES, default="real")


# ---------------------------------------------------------------- health / status
@api.get("/health")
def health():
    db_ok, db_detail = check_db(_db())
    engine = _engine()
    return success(
        {
            "status": "ok" if db_ok else "degraded",
            "version": __version__,
            "server_time": datetime.now(timezone.utc).isoformat(),
            "database": {"ok": db_ok, **db_detail},
            "monitor": {
                "running": bool(engine and engine.running),
                "cycles": engine.cycles if engine else 0,
                "last_cycle_at": engine.last_cycle_at if engine else None,
            },
        },
        status=200 if db_ok else 503,
    )


def _probe_view(m):
    if not m:
        return None
    return {k: m.get(k) for k in ("ts", "ok", "status", "rtt_ms", "loss_pct", "error", "target")}


def _current_state(source, latest):
    """healthy | warning | failure | stale | unknown, plus the likely layer if any."""
    if not latest:
        return "unknown", None
    interval = (_cfg()["monitor"]["interval_s"] if source == "real"
                else _sim().status().get("interval_s") or _cfg()["simulation"]["interval_s"])
    newest = max(m["ts"] for m in latest.values())
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(newest)).total_seconds()

    if source == "real":
        engine = _engine()
        decision = engine.pipeline.last_decision if engine else None
        if not engine or not engine.running or age > 3 * interval:
            return "stale", None
        layer = decision.layer if decision else None
    else:
        sim = _sim().status()
        if not sim.get("running"):
            return "stale", None
        layer = sim.get("state") if sim.get("state") != "healthy" else None
    if not layer:
        return "healthy", None
    return layer[1], layer[0]


@api.get("/status")
def status():
    source = _source()
    latest = queries.latest_measurements_for(_db(), source)
    state, layer = _current_state(source, latest)
    iface = latest.get("interface") or {}
    detail = iface.get("detail") or {}
    engine = _engine()
    return success({
        "source": source,
        "state": state,
        "likely_layer": layer,
        "updated_at": max((m["ts"] for m in latest.values()), default=None),
        "probes": {p: _probe_view(latest.get(p)) for p in PROBES},
        "link": {k: detail.get(k) for k in ("interface", "gateway", "ssid", "signal_pct")},
        "open_incident": queries.open_incident(_db(), source),
        "monitor": {"running": bool(engine and engine.running),
                    "interval_s": _cfg()["monitor"]["interval_s"]},
        "simulation": _sim().status(),
    })


# ---------------------------------------------------------------- history
@api.get("/measurements")
def measurements():
    minutes = int_param(request.args, "minutes", 15, 1, 1440)
    return success(queries.measurements(
        _db(), since=since_minutes(minutes),
        probe=choice_param(request.args, "probe", PROBES),
        source=choice_param(request.args, "source", SOURCES),
        limit=int_param(request.args, "limit", 1000, 1, 5000)))


@api.get("/measurements/series")
def measurement_series():
    minutes = int_param(request.args, "minutes", 15, 1, 1440)
    source = _source()
    since = since_minutes(minutes)
    incidents = [i for i in queries.incidents(_db(), source=source, limit=50)
                 if i["ended_at"] is None or i["ended_at"] >= since]
    return success({
        "source": source,
        "points": queries.series(_db(), since, source),
        "incidents": [{k: i[k] for k in ("id", "started_at", "ended_at", "likely_layer",
                                         "severity", "status")} for i in incidents],
        "thresholds": {k: _cfg()["detection"][k] for k in
                       ("gateway_rtt_warn_ms", "external_rtt_warn_ms", "loss_warn_pct",
                        "dns_slow_ms")},
    })


@api.get("/events")
def events():
    minutes = int_param(request.args, "minutes", 60, 1, 1440)
    rows = queries.events(
        _db(), since=since_minutes(minutes),
        event_type=choice_param(request.args, "type", EVENT_TYPES),
        limit=int_param(request.args, "limit", 200, 1, 2000))
    source = choice_param(request.args, "source", SOURCES)
    if source:
        rows = [r for r in rows if r["source"] == source]
    return success(list(reversed(rows)))  # newest first for the event list


# ---------------------------------------------------------------- incidents
@api.get("/incidents")
def incidents():
    return success(queries.incidents(
        _db(), status=choice_param(request.args, "status", ("open", "resolved")),
        source=choice_param(request.args, "source", SOURCES),
        limit=int_param(request.args, "limit", 50, 1, 200)))


@api.get("/incidents/<int:incident_id>")
def incident(incident_id):
    detail = queries.incident(_db(), incident_id)
    if detail is None:
        return error("not_found", f"incident {incident_id} does not exist", 404)
    detail.pop("measurements")
    detail.pop("events")
    detail["counts"] = queries.incident_counts(_db(), incident_id)
    return success(detail)


@api.get("/incidents/<int:incident_id>/timeline")
def incident_timeline(incident_id):
    try:
        tl = build_timeline(_db(), incident_id, _cfg()["detection"])
    except IncidentNotFound:
        return error("not_found", f"incident {incident_id} does not exist", 404)
    tl.pop("frames")
    return success(tl)


@api.get("/incidents/<int:incident_id>/replay")
def incident_replay(incident_id):
    try:
        tl = build_timeline(_db(), incident_id, _cfg()["detection"])
    except IncidentNotFound:
        return error("not_found", f"incident {incident_id} does not exist", 404)
    return success({k: tl[k] for k in ("incident", "data_source", "classification",
                                       "earliest_anomaly", "sequence", "recovery",
                                       "frames", "summary")})


# ---------------------------------------------------------------- simulation
@api.get("/simulation")
def simulation():
    return success({"scenarios": _sim().scenarios(), "status": _sim().status()})


def _json_body():
    """POST bodies must be JSON. This also blocks simple cross-site form posts."""
    if not request.is_json:
        raise InvalidParameter("send a JSON body with Content-Type: application/json")
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise InvalidParameter("JSON body must be an object")
    return body


@api.post("/simulation/start")
def simulation_start():
    body = _json_body()
    scenario = body.get("scenario")
    if not isinstance(scenario, str) or not scenario:
        raise InvalidParameter("'scenario' is required")
    realtime = bool_param(body, "realtime", True)
    interval = number_param(body, "interval_s", None, 1, 10)
    try:
        return success(_sim().start(scenario, realtime=realtime, interval_s=interval), 202)
    except UnknownScenario as exc:
        return error("invalid_parameter", str(exc), 400)
    except SimulationBusy as exc:
        return error("conflict", str(exc), 409)


@api.post("/simulation/stop")
def simulation_stop():
    _json_body()
    return success(_sim().stop())
