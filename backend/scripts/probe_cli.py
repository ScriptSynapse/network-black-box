"""Phase 2 command-line test: print REAL network measurements, one cycle at a time.

Usage (from backend/, venv active):
    python scripts/probe_cli.py              # 5 cycles
    python scripts/probe_cli.py --cycles 0   # run until Ctrl+C
    python scripts/probe_cli.py --json       # raw structured records
Nothing is written to the database by this script.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blackbox.config import ConfigError, load_config  # noqa: E402
from blackbox.monitor.engine import MonitorEngine, format_ts_local  # noqa: E402


def fmt(m):
    if m.status == "skipped":
        return f"SKIPPED ({m.error})"
    if not m.ok:
        extra = f", loss {m.loss_pct:.0f}%" if m.loss_pct is not None else ""
        return f"FAIL    ({m.error}{extra})"
    parts = []
    if m.rtt_ms is not None:
        parts.append(f"{m.rtt_ms:.1f} ms")
    if m.loss_pct is not None:
        parts.append(f"loss {m.loss_pct:.0f}%")
    return "OK      " + ", ".join(parts)


def print_cycle(n, measurements, events):
    iface = measurements[0]
    print(f"\n--- cycle {n} @ {format_ts_local(iface.ts)} ---")
    d = iface.detail
    if iface.ok:
        wifi = f"  ssid={d.get('ssid')} signal={d.get('signal_pct')}%" if d.get("ssid") else ""
        print(f"  interface      OK      {d.get('interface')} ip={d.get('ip')} gw={d.get('gateway')}{wifi}")
    else:
        print(f"  interface      {fmt(iface)}")
    for m in measurements[1:]:
        print(f"  {m.probe:<14} {fmt(m):<34} target={m.target}")
    for e in events:
        print(f"  ** EVENT [{e.type}] {e.message}")


def main():
    parser = argparse.ArgumentParser(description="Show real network probe results.")
    parser.add_argument("--cycles", type=int, default=5, help="number of cycles (0 = forever)")
    parser.add_argument("--json", action="store_true", help="print raw JSON records")
    args = parser.parse_args()

    try:
        config = load_config()
    except ConfigError as exc:
        sys.exit(f"Config error: {exc}")

    engine = MonitorEngine(config["monitor"])
    interval = engine.interval_s
    print(f"Probing every {interval:g} s. All values below are REAL measurements. Ctrl+C to stop.")
    n = 0
    try:
        while args.cycles == 0 or n < args.cycles:
            n += 1
            started = time.monotonic()
            measurements, events = engine.run_cycle()
            if args.json:
                print(json.dumps({"measurements": [m.to_dict() for m in measurements],
                                  "events": [e.to_dict() for e in events]}, indent=2))
            else:
                print_cycle(n, measurements, events)
            print(f"  (cycle took {time.monotonic() - started:.2f} s)")
            if args.cycles == 0 or n < args.cycles:
                time.sleep(max(0.0, interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        engine.stop()


if __name__ == "__main__":
    main()
