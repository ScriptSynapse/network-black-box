"""The probe cycle loop.

Every `interval_s` seconds:
  1. read the interface (sets which gateway to ping)
  2. run gateway / external / DNS probes in parallel, each with its own timeout
  3. compare the interface with last cycle -> state_change events
  4. pass measurements + events to every registered sink (the recorder in Phase 3)
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from blackbox.models import Event, utc_now_iso
from blackbox.monitor import probes

log = logging.getLogger("blackbox.monitor")

WATCHED_FIELDS = ("interface", "ip", "gateway", "ssid")


class MonitorEngine:
    def __init__(self, monitor_config, probe_funcs=None):
        self.cfg = monitor_config
        self.interval_s = float(monitor_config["interval_s"])
        self.probe = probe_funcs or probes  # tests pass fakes here
        self.sinks = []
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="probe")
        self._stop = threading.Event()
        self._thread = None
        self._last_interface = None
        self._last_cycle_wall = None
        self.last_cycle_at = None
        self.cycles = 0

    # ---------- public API ----------
    def add_sink(self, func):
        """func(measurements, events) is called after every cycle."""
        self.sinks.append(func)

    def run_cycle(self):
        """Run one probe cycle and return (measurements, events)."""
        events = self._check_time_gap()

        iface_m = self.probe.probe_interface(self.cfg.get("gateway") or None)
        gateway = iface_m.detail.get("gateway")
        events += self._interface_events(iface_m)

        ext = self.cfg["external_host"]
        timeout_ms = int(self.cfg["timeout_ms"])
        if not iface_m.ok:
            reason = iface_m.error or "interface unavailable"
            others = [
                probes.skipped("gateway", gateway, reason),
                probes.skipped("external_icmp", ext, reason),
                probes.skipped("external_tcp", f"{ext}:{self.cfg['external_tcp_port']}", reason),
                probes.skipped("dns", self.cfg["dns_domain"], reason),
            ]
        else:
            jobs = [
                self._pool.submit(self.probe.probe_ping, "gateway", gateway, 1, timeout_ms)
                if gateway else None,
                self._pool.submit(self.probe.probe_ping, "external_icmp", ext,
                                  int(self.cfg["ping_count"]), timeout_ms),
                self._pool.submit(self.probe.probe_tcp, ext, int(self.cfg["external_tcp_port"]),
                                  timeout_ms / 1000),
                self._pool.submit(self.probe.probe_dns, self.cfg["dns_domain"],
                                  timeout_ms / 1000, self.cfg.get("dns_server") or None),
            ]
            others = [j.result() if j else probes.skipped("gateway", None, "no gateway found")
                      for j in jobs]

        measurements = [iface_m] + others
        self.cycles += 1
        self.last_cycle_at = utc_now_iso()
        for sink in self.sinks:
            try:
                sink(measurements, events)
            except Exception:  # a broken sink must not stop monitoring
                log.exception("Sink failed")
        return measurements, events

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="monitor", daemon=True)
        self._thread.start()
        log.info("Monitor started", extra={"data": {"interval_s": self.interval_s}})

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.interval_s + 5)
        self._pool.shutdown(wait=False, cancel_futures=True)
        log.info("Monitor stopped")

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    # ---------- internals ----------
    def _loop(self):
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.run_cycle()
            except Exception:
                log.exception("Probe cycle failed")
            # Keep a steady rhythm: sleep only for what is left of the interval.
            self._stop.wait(max(0.0, self.interval_s - (time.monotonic() - started)))

    def _check_time_gap(self):
        """A gap much longer than the interval usually means the laptop slept."""
        now = time.time()
        events = []
        if self._last_cycle_wall and now - self._last_cycle_wall > 3 * self.interval_s:
            gap = round(now - self._last_cycle_wall, 1)
            events.append(Event(
                type="note", origin="measured",
                message=f"Monitoring paused for {gap} s (sleep or system load); not an outage",
                evidence={"gap_s": gap},
            ))
            self._last_interface = None  # don't report changes across the gap as live events
        self._last_cycle_wall = now
        return events

    def _interface_events(self, iface_m):
        current = {k: iface_m.detail.get(k) for k in WATCHED_FIELDS}
        current["connected"] = iface_m.ok
        previous, self._last_interface = self._last_interface, current
        if previous is None:
            return []

        events = []
        if previous["connected"] != current["connected"]:
            events.append(Event(
                type="state_change", probe="interface",
                message="Interface connected" if current["connected"]
                else f"Interface lost: {iface_m.error}",
                evidence={"before": previous, "after": current},
            ))
        for key in WATCHED_FIELDS:
            if current["connected"] and previous["connected"] and previous[key] != current[key]:
                events.append(Event(
                    type="state_change", probe="interface",
                    message=f"{key} changed: {previous[key]} -> {current[key]}",
                    evidence={"field": key, "before": previous[key], "after": current[key]},
                ))
        return events


def format_ts_local(iso_ts):
    """Convert a stored UTC timestamp to local time for printing."""
    return datetime.fromisoformat(iso_ts).astimezone().strftime("%H:%M:%S")
