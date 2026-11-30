"""Incident state machine.

The detector does not touch the database. For each cycle it returns a Decision:
events to record, and whether to open / escalate / close an incident.
The Pipeline (blackbox/pipeline.py) carries those out with the Recorder.

States:  HEALTHY --(N problem cycles in a row)--> OPEN --(M healthy cycles in a row)--> HEALTHY
While OPEN, a worse layer escalates the same incident instead of opening a new one.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from blackbox.detection.rules import (
    LAYER_EXPLANATION, LAYER_RANK, SYMPTOMS, UNMEASURABLE_WHEN, by_probe, classify,
    find_symptoms,
)
from blackbox.models import Event

MESSAGES = {
    "interface_down": "Network interface disconnected ({error})",
    "gateway_down": "Gateway {target} stopped responding",
    "external_down": "External host {target} unreachable (ICMP and TCP)",
    "dns_fail": "DNS lookups failing ({error})",
    "packet_loss": "Packet loss {mean_pct}% to external host",
    "gateway_slow": "Gateway latency rose to {median_ms} ms",
    "external_slow": "Internet latency rose to {median_ms} ms",
    "dns_slow": "DNS responses slowed to {median_ms} ms",
}
CLEARED = {
    "interface_down": "Network interface reconnected",
    "gateway_down": "Gateway responding again",
    "external_down": "External host reachable again",
    "dns_fail": "DNS lookups succeeding again",
    "packet_loss": "Packet loss back below threshold",
    "gateway_slow": "Gateway latency back to normal",
    "external_slow": "Internet latency back to normal",
    "dns_slow": "DNS response time back to normal",
}
LAYER_NAME = {"interface": "interface / Wi-Fi link", "gateway": "local gateway",
              "external": "external connectivity", "dns": "DNS",
              "degradation": "general degradation"}


@dataclass
class Decision:
    ts: str
    events: list = field(default_factory=list)
    open: dict = None       # {started_at, likely_layer, severity}
    escalate: dict = None   # {likely_layer, severity}
    close: dict = None      # {ended_at}
    layer: tuple = None     # this cycle's (layer, severity) or None if healthy


def _seconds_between(a, b):
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 1)


class Detector:
    def __init__(self, cfg, source="real"):
        self.cfg = cfg
        self.source = source
        self.window = deque(maxlen=int(cfg["window_cycles"]))
        self.active = {}            # symptom -> details, currently active
        self.problem_cycles = []    # (ts, (layer, severity)) for the current streak
        self.healthy_streak = 0
        self.first_healthy_ts = None
        self.incident = None        # (layer, severity) while open, else None
        self.incident_started = None

    @property
    def is_open(self):
        return self.incident is not None

    def process(self, measurements):
        cycle = by_probe(measurements)
        ts = measurements[0].ts
        self.window.append(cycle)
        d = Decision(ts=ts)

        symptoms = find_symptoms(list(self.window), self.cfg)
        self._symptom_events(symptoms, d)
        d.layer = classify(symptoms, self.cfg)

        if d.layer:
            self.healthy_streak = 0
            self.problem_cycles.append((ts, d.layer))
            if self.is_open:
                self._maybe_escalate(d)
            elif len(self.problem_cycles) >= self.cfg["open_after_cycles"]:
                self._open(d)
        else:
            self.healthy_streak += 1
            if self.healthy_streak == 1:
                self.first_healthy_ts = ts
            if self.is_open:
                if self.healthy_streak >= self.cfg["recover_after_cycles"]:
                    self._close(d)
            else:
                self.problem_cycles = []
        return d

    # ---------- internals ----------
    def _event(self, d, type_, message, probe=None, evidence=None, origin="measured"):
        d.events.append(Event(type=type_, message=message, probe=probe, evidence=evidence or {},
                              origin=origin, source=self.source, ts=d.ts))

    def _symptom_events(self, symptoms, d):
        # Carry over symptoms that cannot be measured right now (e.g. latency while down).
        for hard, hidden in UNMEASURABLE_WHEN.items():
            if hard in symptoms:
                for name in hidden:
                    if name in self.active and name not in symptoms:
                        symptoms[name] = self.active[name]
        for name in SYMPTOMS:  # fixed order keeps the timeline stable
            details = symptoms.get(name)
            event_type, probe = SYMPTOMS[name]
            if details and name not in self.active:
                self._event(d, event_type, MESSAGES[name].format(**details), probe,
                            {"symptom": name, **details})
            elif not details and name in self.active:
                self._event(d, "recovery", CLEARED[name], probe, {"symptom": name})
        self.active = symptoms

    def _open(self, d):
        worst = max((layer for _, layer in self.problem_cycles), key=LAYER_RANK.get)
        started_at = self.problem_cycles[0][0]
        self.incident, self.incident_started = worst, started_at
        layer, severity = worst
        d.open = {"started_at": started_at, "likely_layer": layer, "severity": severity}
        self._event(
            d, severity,
            f"Incident opened: likely {LAYER_NAME[layer]} {severity} "
            f"(problem sustained for {len(self.problem_cycles)} cycles)",
            evidence={"likely_layer": layer, "severity": severity,
                      "explanation": LAYER_EXPLANATION[layer],
                      "active_symptoms": sorted(self.active)},
            origin="inferred",
        )

    def _maybe_escalate(self, d):
        if LAYER_RANK[d.layer] <= LAYER_RANK[self.incident]:
            return
        before, self.incident = self.incident, d.layer
        layer, severity = d.layer
        d.escalate = {"likely_layer": layer, "severity": severity}
        self._event(
            d, "escalation",
            f"Escalated: {LAYER_NAME[before[0]]} {before[1]} -> {LAYER_NAME[layer]} {severity}",
            evidence={"from": list(before), "to": [layer, severity],
                      "explanation": LAYER_EXPLANATION[layer],
                      "active_symptoms": sorted(self.active)},
            origin="inferred",
        )

    def _close(self, d):
        ended_at = self.first_healthy_ts
        duration = _seconds_between(self.incident_started, ended_at)
        d.close = {"ended_at": ended_at}
        self._event(
            d, "recovery",
            f"Network recovered: {self.healthy_streak} healthy cycles in a row; "
            f"incident lasted {duration:g} s",
            evidence={"ended_at": ended_at, "duration_s": duration}, origin="inferred",
        )
        self.incident = self.incident_started = None
        self.problem_cycles = []
