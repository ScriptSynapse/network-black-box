"""Start the Network Black Box backend (API + background monitor).

Usage (from the backend/ folder, with the venv active):
    python run.py
"""

import sys

from blackbox import create_app
from blackbox.config import ConfigError, load_config


def main():
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        sys.exit(1)

    app = create_app(config, start_monitor=True)
    server = config["server"]
    try:
        # use_reloader=False: the debug reloader would start a second monitor thread.
        app.run(host=server["host"], port=server["port"], debug=server["debug"],
                use_reloader=False)
    finally:
        app.extensions["simulation"].stop()
        engine = app.extensions.get("monitor")
        if engine:
            engine.stop()
        if app.extensions.get("recorder"):
            app.extensions["recorder"].close()


if __name__ == "__main__":
    main()
