"""Run a scenario through its own Pipeline (own detector) into the shared database."""

import logging

from blackbox.pipeline import Pipeline
from blackbox.simulation.simulator import get_scenario, run_scenario
from blackbox.storage.recorder import Recorder

log = logging.getLogger("blackbox.simulation")


def run_simulation(config, scenario, realtime=False, recorder=None, stop_event=None,
                   on_cycle=None, interval_s=None, seed=None):
    """Returns the ids of incidents the scenario produced.

    recorder: pass the server's Recorder when running inside the app; otherwise a
    temporary one is opened (CLI use). on_cycle(measurements, decision) is optional
    and only used for printing progress.
    """
    get_scenario(scenario)  # fail early on an unknown name
    db_path = config["database"]["path"]
    own_recorder = recorder is None
    recorder = recorder or Recorder(db_path, config["retention"])
    pipeline = Pipeline(recorder, config["detection"], db_path, source="simulated",
                        scenario=scenario)

    def sink(measurements, events):
        decision = pipeline.on_cycle(measurements, events)
        if on_cycle:
            on_cycle(measurements, decision)

    log.info("Simulation started", extra={"data": {"scenario": scenario, "realtime": realtime}})
    try:
        run_scenario(scenario, sink,
                     interval_s=interval_s or config["simulation"]["interval_s"],
                     seed=config["simulation"]["seed"] if seed is None else seed,
                     realtime=realtime, stop_event=stop_event)
    finally:
        if own_recorder:
            recorder.close()
    log.info("Simulation finished", extra={"data": {"incidents": pipeline.incident_ids}})
    return pipeline.incident_ids
