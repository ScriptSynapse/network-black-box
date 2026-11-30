"""Network Black Box backend: Flask app factory."""

import logging

from flask import Flask

__version__ = "0.9.0"


def create_app(config=None, start_monitor=False):
    """Build the Flask app.

    start_monitor=True also starts the background monitor and recorder
    (run.py does this; tests do not).
    """
    from blackbox.api.responses import register_error_handlers
    from blackbox.api.routes import api
    from blackbox.config import load_config
    from blackbox.logging_setup import setup_logging
    from blackbox.storage.db import init_db

    config = config or load_config()
    logger = setup_logging(config["logging"])

    app = Flask(__name__)
    app.config["BLACKBOX"] = config
    app.json.sort_keys = False
    app.extensions["monitor"] = None
    app.extensions["recorder"] = None

    init_db(config["database"]["path"])
    app.register_blueprint(api)
    register_error_handlers(app)

    if start_monitor:
        from blackbox.storage.recorder import Recorder
        recorder = Recorder(config["database"]["path"], config["retention"])
        recorder.close_stale_incidents()  # left open by a previous crash / Ctrl+C
        app.extensions["recorder"] = recorder
        if config["monitor"]["enabled"]:
            app.extensions["monitor"] = _start_monitor(config, recorder)

    from blackbox.simulation.controller import SimulationController
    app.extensions["simulation"] = SimulationController(config, app.extensions["recorder"])

    logger.info("App created", extra={"data": {"version": __version__}})
    return app


def _start_monitor(config, recorder):
    from blackbox.monitor.engine import MonitorEngine
    from blackbox.pipeline import Pipeline

    db_path = config["database"]["path"]
    pipeline = Pipeline(recorder, config["detection"], db_path, source="real")
    engine = MonitorEngine(config["monitor"])
    engine.add_sink(pipeline.on_cycle)
    engine.pipeline = pipeline
    engine.recorder = recorder
    engine.start()
    logging.getLogger("blackbox").info("Monitoring real network; data source = real")
    return engine
