"""Turn a scenario into simulated Measurement records and feed them to a sink.

- Every record has source='simulated' and detail.scenario / detail.phase.
- A fixed seed makes every run identical (repeatable demos and tests).
- realtime=True sleeps between cycles and stamps the current time (live demo).
  realtime=False runs instantly with timestamps spaced `interval_s` apart,
  ending at "now" (tests and quick checks).
"""

import random
import threading
import time
from datetime import datetime, timedelta, timezone

from blackbox.models import Measurement
from blackbox.simulation.scenarios import DOWN, SCENARIOS

GATEWAY = "192.168.0.1 (simulated)"
EXTERNAL = "1.1.1.1"
DOMAIN = "example.com"
PING_COUNT = 4


class UnknownScenario(ValueError):
    pass


def get_scenario(name):
    if name not in SCENARIOS:
        raise UnknownScenario(f"unknown scenario {name!r}; choose from {sorted(SCENARIOS)}")
    return SCENARIOS[name]


def scenario_cycles(name, interval_s):
    """Yield (phase_name, fraction_through_phase, phase) for every cycle."""
    for ph in get_scenario(name)["phases"]:
        n = max(1, round(ph["seconds"] / interval_s))
        for i in range(n):
            yield ph["name"], (i / (n - 1) if n > 1 else 1.0), ph


def _ramp(value, frac, rng, jitter=0.08, spread=False):
    """Linear ramp start->end with +-jitter. spread=True picks anywhere in [start, end] instead."""
    if value is DOWN:
        return DOWN
    start, end = value
    base = rng.uniform(start, end) if spread else start + (end - start) * frac
    return round(max(0.5, base * (1 + rng.uniform(-jitter, jitter))), 1)


def build_cycle(scenario, phase_name, frac, ph, ts, rng):
    """One cycle of five simulated measurements, all stamped with the same ts."""
    detail = {"scenario": scenario, "phase": phase_name}

    def m(**kw):
        return Measurement(source="simulated", ts=ts, detail=dict(detail), **kw)

    if not ph["iface"]:
        reason = "no default route (disconnected?)"
        return [m(probe="interface", ok=False, error=reason)] + [
            m(probe=p, ok=False, target=t, status="skipped", error=reason)
            for p, t in (("gateway", GATEWAY), ("external_icmp", EXTERNAL),
                         ("external_tcp", f"{EXTERNAL}:443"), ("dns", DOMAIN))]

    out = [m(probe="interface", ok=True, target="Wi-Fi (simulated)")]

    jitter = ph.get("jitter", 0.08)
    spread = "jitter" in ph  # noisy phases: values jump around the range, like a real hotspot
    gw = _ramp(ph["gw"], frac, rng, jitter, spread)
    out.append(m(probe="gateway", ok=True, target=GATEWAY, rtt_ms=gw, loss_pct=0.0)
               if gw is not DOWN else
               m(probe="gateway", ok=False, target=GATEWAY, status="timeout",
                 loss_pct=100.0, error="no reply"))

    ext = _ramp(ph["ext"], frac, rng, jitter, spread)
    loss_target = (rng.uniform(*ph["loss"]) if spread
                   else ph["loss"][0] + (ph["loss"][1] - ph["loss"][0]) * frac)  # % chance per packet
    replies = 0 if ext is DOWN else sum(rng.random() * 100 >= loss_target for _ in range(PING_COUNT))
    if replies:
        out.append(m(probe="external_icmp", ok=True, target=EXTERNAL, rtt_ms=ext,
                     loss_pct=round(100 * (PING_COUNT - replies) / PING_COUNT, 1)))
    else:
        out.append(m(probe="external_icmp", ok=False, target=EXTERNAL, status="timeout",
                     loss_pct=100.0, error="no reply"))

    tcp = _ramp(ph["tcp"], frac, rng, jitter, spread)
    out.append(m(probe="external_tcp", ok=True, target=f"{EXTERNAL}:443", rtt_ms=tcp)
               if tcp is not DOWN else
               m(probe="external_tcp", ok=False, target=f"{EXTERNAL}:443", status="timeout",
                 error="connect timed out"))

    dns = _ramp(ph["dns"], frac, rng, jitter, spread)
    out.append(m(probe="dns", ok=True, target=DOMAIN, rtt_ms=dns)
               if dns is not DOWN else
               m(probe="dns", ok=False, target=DOMAIN, status="timeout", error="DNS timeout"))
    return out


def run_scenario(name, sink, interval_s=5, seed=42, realtime=False, stop_event=None,
                 start=None):
    """Feed every cycle of a scenario to sink(measurements, events). Returns cycle count."""
    rng = random.Random(seed)
    cycles = list(scenario_cycles(name, interval_s))
    stop_event = stop_event or threading.Event()
    if start is None and not realtime:
        start = datetime.now(timezone.utc) - timedelta(seconds=interval_s * (len(cycles) - 1))

    for i, (phase_name, frac, ph) in enumerate(cycles):
        if stop_event.is_set():
            return i
        began = time.monotonic()
        moment = datetime.now(timezone.utc) if realtime else start + timedelta(seconds=interval_s * i)
        ts = moment.isoformat(timespec="milliseconds")
        sink(build_cycle(name, phase_name, frac, ph, ts, rng), [])
        if realtime and i < len(cycles) - 1:
            stop_event.wait(max(0.0, interval_s - (time.monotonic() - began)))
    return len(cycles)
