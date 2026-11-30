"""Runs ONE simulation at a time in a background thread, for the API."""

import threading
from datetime import datetime, timezone

from blackbox.simulation.runner import run_simulation
from blackbox.simulation.scenarios import SCENARIOS
from blackbox.simulation.simulator import get_scenario, scenario_cycles


class SimulationBusy(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class SimulationController:
    def __init__(self, config, recorder=None):
        self.config = config
        self.recorder = recorder  # the server's recorder; None = run_simulation opens one
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._state = {"running": False}

    @staticmethod
    def scenarios():
        return [{"name": name, "title": sc["title"],
                 "duration_s": sum(p["seconds"] for p in sc["phases"]),
                 "phases": [{"name": p["name"], "seconds": p["seconds"]} for p in sc["phases"]]}
                for name, sc in SCENARIOS.items()]

    def status(self):
        with self._lock:
            return dict(self._state)

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self, scenario, realtime=True, interval_s=None):
        get_scenario(scenario)  # raises UnknownScenario
        interval_s = interval_s or self.config["simulation"]["interval_s"]
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise SimulationBusy(f"simulation '{self._state.get('scenario')}' is still running")
            self._stop.clear()
            self._state = {
                "running": True, "scenario": scenario, "realtime": realtime,
                "interval_s": interval_s, "started_at": _now(), "finished_at": None,
                "cycle": 0, "total_cycles": len(list(scenario_cycles(scenario, interval_s))),
                "phase": None, "state": None, "incident_ids": [], "error": None,
                "stopped": False,
            }
            self._thread = threading.Thread(
                target=self._run, args=(scenario, realtime, interval_s),
                name="simulation", daemon=True)
            self._thread.start()
        return self.status()

    def stop(self):
        self._stop.set()
        with self._lock:
            if self._state.get("running"):
                self._state["stopped"] = True
        return self.status()

    def wait(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)

    def _on_cycle(self, measurements, decision):
        with self._lock:
            self._state["cycle"] += 1
            self._state["phase"] = measurements[0].detail.get("phase")
            self._state["state"] = list(decision.layer) if decision.layer else "healthy"

    def _run(self, scenario, realtime, interval_s):
        try:
            ids = run_simulation(self.config, scenario, realtime=realtime,
                                 recorder=self.recorder, stop_event=self._stop,
                                 on_cycle=self._on_cycle, interval_s=interval_s)
            with self._lock:
                self._state["incident_ids"] = ids
        except Exception as exc:  # reported through /api/simulation, never crashes the server
            with self._lock:
                self._state["error"] = str(exc)
        finally:
            with self._lock:
                self._state["running"] = False
                self._state["finished_at"] = _now()
