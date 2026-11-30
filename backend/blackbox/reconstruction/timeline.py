"""Rebuild an incident from recorded data only.

build_timeline() reads the incident's pinned measurements and events and returns:
  classification   likely layer + explanation + evidence           (inferred)
  earliest_anomaly first abnormal reading before/at the start      (measured)
  sequence         numbered story: what went wrong, in order
  recovery         how the network came back, in order
  frames           one snapshot per probe cycle, for replay
  summary          a short paragraph for the incident list
Every sequence item and frame carries a label: measured / inferred / simulated.
Nothing here invents data: if something was not recorded, it is reported as missing.
"""

from datetime import datetime

from blackbox.detection.detector import LAYER_NAME
from blackbox.detection.rules import LAYER_EXPLANATION, measurement_anomaly
from blackbox.storage import queries

PROBE_ORDER = ("interface", "gateway", "external_icmp", "external_tcp", "dns")


class IncidentNotFound(LookupError):
    pass


def label(row):
    """Display label: simulated data is always 'simulated'; otherwise measured/inferred."""
    return "simulated" if row.get("source") == "simulated" else row.get("origin", "measured")


def _t(ts):
    return datetime.fromisoformat(ts)


def _offset(ts, ref):
    return round((_t(ts) - _t(ref)).total_seconds(), 1) + 0.0  # + 0.0 turns -0.0 into 0.0


def _local(ts):
    return _t(ts).astimezone().strftime("%H:%M:%S")


def group_cycles(measurements):
    """Split measurements (in insert order) into cycles; each cycle starts at 'interface'."""
    cycles, current = [], None
    for m in sorted(measurements, key=lambda r: r["id"]):
        if m["probe"] == "interface" or current is None:
            current = {"ts": m["ts"], "probes": {}}
            cycles.append(current)
        current["probes"][m["probe"]] = m
    return cycles


def _probe_view(m):
    return {k: m.get(k) for k in ("ok", "status", "rtt_ms", "loss_pct", "error", "target")}


def build_frames(cycles, events, incident):
    """One replay frame per cycle, with the events that happened in that cycle."""
    started, ended = incident["started_at"], incident["ended_at"]
    frames = []
    for i, cycle in enumerate(cycles):
        start = cycle["ts"]
        nxt = cycles[i + 1]["ts"] if i + 1 < len(cycles) else None
        in_cycle = [e for e in events if e["ts"] >= start and (nxt is None or e["ts"] < nxt)]
        if start < started:
            phase = "before"
        elif ended is None or start < ended:
            phase = "during"
        else:
            phase = "after"
        frames.append({
            "index": i,
            "ts": start,
            "offset_s": _offset(start, started),
            "phase": phase,
            "probes": {p: _probe_view(cycle["probes"][p])
                       for p in PROBE_ORDER if p in cycle["probes"]},
            "events": [_event_view(e, started) for e in in_cycle],
            "label": "simulated" if incident["source"] == "simulated" else "measured",
        })
    return frames


def _event_view(e, ref):
    return {"id": e["id"], "ts": e["ts"], "offset_s": _offset(e["ts"], ref), "type": e["type"],
            "probe": e["probe"], "message": e["message"], "origin": e["origin"],
            "source": e["source"], "label": label(e), "evidence": e.get("evidence")}


def find_earliest_anomaly(cycles, incident, cfg):
    """Walk back from the incident start through consecutive abnormal cycles.

    The earliest abnormal reading in that unbroken run is the earliest observed
    anomaly. A normal cycle in between ends the search (it was a separate blip).
    """
    started = incident["started_at"]
    candidates = [c for c in cycles if c["ts"] <= started]
    earliest = None
    for cycle in reversed(candidates):
        found = [(m, measurement_anomaly(m, cfg)) for m in cycle["probes"].values()]
        found = [(m, why) for m, why in found if why]
        if not found:
            break
        earliest = found
    if not earliest:
        return None
    first_probe = min(earliest, key=lambda pair: PROBE_ORDER.index(pair[0]["probe"]))
    m, why = first_probe
    return {
        "ts": m["ts"],
        "probe": m["probe"],
        "description": why,
        "also_abnormal": [w for _, w in earliest if w != why],
        "lead_time_s": _offset(started, m["ts"]),
        "label": "simulated" if m["source"] == "simulated" else "measured",
    }


def build_sequence(events, incident):
    """The story of the failure: symptom starts and escalations, before recovery begins."""
    ended = incident["ended_at"]
    seq = []
    for e in events:
        if ended and e["ts"] >= ended:
            break
        if e["type"] in ("warning", "failure", "escalation", "state_change", "note"):
            seq.append(e)
    return seq


def build_recovery(events, incident):
    return [e for e in events if e["type"] == "recovery"
            and (incident["ended_at"] is None or e["ts"] >= incident["ended_at"])]


def _peak_evidence(cycles, incident):
    """The probe readings from the worst cycle (most failed probes) during the incident."""
    during = [c for c in cycles if c["ts"] >= incident["started_at"]
              and (incident["ended_at"] is None or c["ts"] < incident["ended_at"])]
    if not during:
        return None
    worst = max(during, key=lambda c: sum(not m["ok"] for m in c["probes"].values()))
    return {"ts": worst["ts"],
            "probes": {p: _probe_view(worst["probes"][p])
                       for p in PROBE_ORDER if p in worst["probes"]}}


def build_summary(incident, earliest, sequence, recovery):
    sim = incident["source"] == "simulated"
    layer = LAYER_NAME[incident["likely_layer"]]
    parts = []
    if sim:
        parts.append(f"[SIMULATED: {incident.get('scenario') or 'scenario'}]")
    parts.append(f"Likely {layer} {incident['severity']} (inferred from which probes failed).")
    if earliest:
        lead = earliest["lead_time_s"]
        when = f"{lead:g} s before the incident started" if lead > 0 else "as the incident started"
        parts.append(f"Earliest observed anomaly at {_local(earliest['ts'])}, {when}: "
                     f"{earliest['description']}.")
    steps = [e["message"] for e in sequence if e["origin"] == "measured"]
    if steps:
        parts.append("Sequence: " + " -> ".join(steps) + ".")
    if incident["ended_at"]:
        duration = _offset(incident["ended_at"], incident["started_at"])
        parts.append(f"Recovered at {_local(incident['ended_at'])} after {duration:g} s.")
    else:
        parts.append("Not yet recovered.")
    return " ".join(parts)


def build_timeline(db_path, incident_id, detection_cfg):
    data = queries.incident(db_path, incident_id)
    if data is None:
        raise IncidentNotFound(incident_id)

    measurements, events = data.pop("measurements"), data.pop("events")
    incident = data
    started = incident["started_at"]
    cycles = group_cycles(measurements)

    earliest = find_earliest_anomaly(cycles, incident, detection_cfg)
    sequence = build_sequence(events, incident)
    recovery = build_recovery(events, incident)

    return {
        "incident": incident,
        "data_source": incident["source"],
        "classification": {
            "likely_layer": incident["likely_layer"],
            "layer_name": LAYER_NAME[incident["likely_layer"]],
            "severity": incident["severity"],
            "explanation": LAYER_EXPLANATION[incident["likely_layer"]],
            "evidence": _peak_evidence(cycles, incident),
            "label": "inferred",
        },
        "earliest_anomaly": earliest,
        "sequence": [{"step": i + 1, **_event_view(e, started)} for i, e in enumerate(sequence)],
        "recovery": {
            "ended_at": incident["ended_at"],
            "duration_s": _offset(incident["ended_at"], started) if incident["ended_at"] else None,
            "steps": [_event_view(e, started) for e in recovery],
        },
        "events": [_event_view(e, started) for e in events],
        "frames": build_frames(cycles, events, incident),
        "summary": build_summary(incident, earliest, sequence, recovery),
        "window": {"from": cycles[0]["ts"] if cycles else None,
                   "to": cycles[-1]["ts"] if cycles else None,
                   "cycles": len(cycles)},
    }
