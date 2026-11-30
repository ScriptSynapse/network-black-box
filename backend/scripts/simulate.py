"""Phase 8: run a SIMULATED fault scenario. Never touches the real network.

Usage (from backend/, venv active):
    python scripts/simulate.py --list
    python scripts/simulate.py                         # demo_outage, instant
    python scripts/simulate.py --realtime              # live: one cycle every 5 s (~2 min)
    python scripts/simulate.py --scenario dns_failure --realtime --interval 3
Results go into the same database, labelled source=simulated.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blackbox.config import load_config  # noqa: E402
from blackbox.logging_setup import setup_logging  # noqa: E402
from blackbox.reconstruction.timeline import build_timeline  # noqa: E402
from blackbox.simulation.runner import run_simulation  # noqa: E402
from blackbox.simulation.scenarios import SCENARIOS  # noqa: E402
from blackbox.simulation.simulator import scenario_cycles  # noqa: E402
from blackbox.storage.db import init_db  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from show_incident import local, print_timeline  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="demo_outage")
    parser.add_argument("--realtime", action="store_true", help="play at real speed")
    parser.add_argument("--interval", type=float, help="seconds per cycle (default from config)")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--frames", action="store_true", help="print replay frames at the end")
    args = parser.parse_args()

    config = load_config()
    if args.list:
        for name, sc in SCENARIOS.items():
            secs = sum(p["seconds"] for p in sc["phases"])
            print(f"  {name:<16} {secs:>4} s  {sc['title']}")
        return
    if args.scenario not in SCENARIOS:
        sys.exit(f"Unknown scenario. Choose from: {', '.join(SCENARIOS)}")

    config["logging"]["level"] = "WARNING"  # keep the console readable
    setup_logging(config["logging"])
    init_db(config["database"]["path"])
    interval = args.interval or config["simulation"]["interval_s"]
    total = len(list(scenario_cycles(args.scenario, interval)))
    print(f"SIMULATION '{args.scenario}': {total} cycles, {interval:g} s apart, "
          f"{'real time' if args.realtime else 'instant'}. Real network is NOT touched.\n")

    def progress(measurements, decision):
        phase = measurements[0].detail["phase"]
        state = f"{decision.layer[0]}/{decision.layer[1]}" if decision.layer else "healthy"
        print(f"  {local(measurements[0].ts)}  {phase:<15} {state}")
        for e in decision.events:
            print(f"      ** [{e.type}/{e.origin}] {e.message}")

    try:
        ids = run_simulation(config, args.scenario, realtime=args.realtime,
                             on_cycle=progress, interval_s=interval)
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
    if not ids:
        print("\nNo incident was detected.")
    for incident_id in ids:
        print_timeline(build_timeline(config["database"]["path"], incident_id,
                                      config["detection"]), args.frames)


if __name__ == "__main__":
    main()
