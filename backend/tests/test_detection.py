"""Phase 4 tests: one incident per outage, correct layer, no false alarms, recovery."""

import random

import pytest

from blackbox.config import DETECTION_DEFAULTS
from blackbox.detection.detector import Detector
from blackbox.models import Measurement
from blackbox.simulation.simulator import run_scenario

CFG = dict(DETECTION_DEFAULTS)


def run(scenario):
    """Feed a simulated scenario to a fresh detector; collect its decisions."""
    det = Detector(CFG, source="simulated")
    decisions = []
    run_scenario(scenario, lambda ms, ev: decisions.append(det.process(ms)))
    return det, decisions


def opened(decisions):
    return [d.open for d in decisions if d.open]


@pytest.mark.parametrize("scenario, layer", [
    ("gateway_failure", "gateway"),
    ("dns_failure", "dns"),
    ("isp_outage", "external"),
    ("wifi_drop", "interface"),
    ("latency_spike", "degradation"),
    ("packet_loss", "degradation"),
])
def test_each_scenario_gives_exactly_one_incident_with_the_right_layer(scenario, layer):
    det, decisions = run(scenario)
    opens = opened(decisions)
    assert len(opens) == 1
    assert opens[0]["likely_layer"] == layer
    assert sum(1 for d in decisions if d.close) == 1
    assert not det.is_open


def test_demo_outage_escalates_within_one_incident():
    _, decisions = run("demo_outage")
    assert len(opened(decisions)) == 1
    path = [opened(decisions)[0]["likely_layer"]] + [d.escalate["likely_layer"]
                                                    for d in decisions if d.escalate]
    assert path[0] == "degradation" and path[-1] == "gateway"
    assert "dns" in path


def test_incident_start_is_backdated_to_first_problem_cycle():
    _, decisions = run("dns_failure")
    first_problem = next(d.ts for d in decisions if d.layer)
    assert opened(decisions)[0]["started_at"] == first_problem


def cycle(ts, gw=5.0, ext=30.0, loss=0.0, dns=8.0, gw_ok=True, dns_ok=True):
    def m(**kw):
        return Measurement(ts=ts, **kw)
    return [
        m(probe="interface", ok=True),
        m(probe="gateway", ok=gw_ok, rtt_ms=gw if gw_ok else None, status="done" if gw_ok else "timeout"),
        m(probe="external_icmp", ok=True, rtt_ms=ext, loss_pct=loss),
        m(probe="external_tcp", ok=True, rtt_ms=ext + 10),
        m(probe="dns", ok=dns_ok, rtt_ms=dns if dns_ok else None),
    ]


def ts(i):
    return f"2026-12-01T10:00:{i:02d}.000+00:00"


def test_hotspot_jitter_does_not_raise_an_incident():
    """Values like Shreya's real hotspot run: gateway 3-68 ms, occasional 25% loss."""
    rng = random.Random(1)
    det = Detector(CFG)
    decisions = [det.process(cycle(ts(i), gw=rng.choice([3, 10, 19, 38, 68]),
                                   ext=rng.uniform(25, 55),
                                   loss=25.0 if i % 9 == 0 else 0.0))
                 for i in range(60)]
    assert opened(decisions) == []


def test_single_failed_cycle_is_not_an_incident():
    det = Detector(CFG)
    decisions = [det.process(cycle(ts(i), gw_ok=(i != 5))) for i in range(12)]
    assert opened(decisions) == []
    assert any(e.type == "failure" for d in decisions for e in d.events)  # still logged


def test_recovery_needs_three_healthy_cycles_in_a_row():
    det = Detector(CFG)
    pattern = [False] * 4 + [True, True, False] + [True] * 3   # dns_ok per cycle
    decisions = [det.process(cycle(ts(i), dns_ok=ok)) for i, ok in enumerate(pattern)]
    closes = [i for i, d in enumerate(decisions) if d.close]
    assert closes == [9]
    assert decisions[9].close["ended_at"] == ts(7)


def test_no_false_recovery_events_while_fully_down():
    _, decisions = run("demo_outage")
    outage = [d for d in decisions if d.layer == ("gateway", "failure")]
    assert outage and not any(e.type == "recovery" for d in outage for e in d.events)


def test_events_are_labelled_measured_or_inferred():
    _, decisions = run("dns_failure")
    events = [e for d in decisions for e in d.events]
    assert {e.origin for e in events} == {"measured", "inferred"}
    assert all(e.source == "simulated" for e in events)
    assert all(e.origin == "inferred" for e in events if "Incident opened" in e.message)
