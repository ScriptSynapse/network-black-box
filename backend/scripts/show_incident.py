"""Phase 5 check: print the reconstructed timeline of an incident.

Usage (from backend/, venv active):
    python scripts/show_incident.py --list          # recent incidents
    python scripts/show_incident.py                 # latest incident
    python scripts/show_incident.py --id 3 --frames # one incident, with replay frames
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blackbox.config import load_config  # noqa: E402
from blackbox.reconstruction.timeline import IncidentNotFound, build_timeline  # noqa: E402
from blackbox.storage import queries  # noqa: E402
from blackbox.storage.db import init_db  # noqa: E402

SYMBOL = {"ok": "+", "bad": "x", "skip": "-"}


def local(ts):
    return datetime.fromisoformat(ts).astimezone().strftime("%H:%M:%S") if ts else "-"


def print_timeline(tl, show_frames):
    inc = tl["incident"]
    print(f"\n=== Incident #{inc['id']}  [{tl['data_source'].upper()}]"
          f"{'  scenario=' + inc['scenario'] if inc.get('scenario') else ''} ===")
    print(f"Status: {inc['status']}   start {local(inc['started_at'])}   end {local(inc['ended_at'])}")

    c = tl["classification"]
    print(f"\nLikely failure layer: {c['layer_name']} ({c['severity']})  [{c['label']}]")
    print(f"  Why: {c['explanation']}")

    a = tl["earliest_anomaly"]
    if a:
        print(f"\nEarliest observed anomaly: {local(a['ts'])}  {a['description']}  "
              f"({a['lead_time_s']:g} s before start)  [{a['label']}]")

    print("\nSequence:")
    for s in tl["sequence"]:
        print(f"  {s['step']:>2}. {local(s['ts'])} ({s['offset_s']:+g}s)  {s['message']}  [{s['label']}]")

    r = tl["recovery"]
    print("\nRecovery:")
    for s in r["steps"]:
        print(f"      {local(s['ts'])} ({s['offset_s']:+g}s)  {s['message']}  [{s['label']}]")
    if r["duration_s"] is not None:
        print(f"  Incident duration: {r['duration_s']:g} s")

    print(f"\nSummary: {tl['summary']}")

    if show_frames:
        print(f"\nReplay frames ({len(tl['frames'])}):   + ok   x failed   - skipped")
        print("  time      offset  phase   iface gw ext tcp dns")
        for f in tl["frames"]:
            marks = []
            for p in ("interface", "gateway", "external_icmp", "external_tcp", "dns"):
                v = f["probes"].get(p)
                marks.append(SYMBOL["skip"] if not v or v["status"] == "skipped"
                             else SYMBOL["ok" if v["ok"] else "bad"])
            note = f"  <- {f['events'][0]['message']}" if f["events"] else ""
            print(f"  {local(f['ts'])}  {f['offset_s']:+6g}  {f['phase']:<7} "
                  f"  {marks[0]}    {marks[1]}  {marks[2]}   {marks[3]}   {marks[4]}{note}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", type=int)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--frames", action="store_true")
    args = parser.parse_args()

    config = load_config()
    db = config["database"]["path"]
    init_db(db)

    if args.list:
        for inc in queries.incidents(db, limit=20):
            print(f"#{inc['id']:<4} {inc['source']:<9} {inc['status']:<8} "
                  f"{local(inc['started_at'])} -> {local(inc['ended_at'])}  "
                  f"{inc['likely_layer']}/{inc['severity']}  {inc.get('scenario') or ''}")
        return

    incident_id = args.id
    if incident_id is None:
        latest = queries.incidents(db, limit=1)
        if not latest:
            sys.exit("No incidents recorded yet. Try: python scripts/simulate.py")
        incident_id = latest[0]["id"]
    try:
        print_timeline(build_timeline(db, incident_id, config["detection"]), args.frames)
    except IncidentNotFound:
        sys.exit(f"Incident #{incident_id} not found.")


if __name__ == "__main__":
    main()
