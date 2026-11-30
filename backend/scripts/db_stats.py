"""Phase 3 check: show what the recorder has stored.

Usage (from backend/, venv active, while or after run.py has been running):
    python scripts/db_stats.py
    python scripts/db_stats.py --latest 10
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blackbox.config import load_config  # noqa: E402
from blackbox.storage import queries  # noqa: E402
from blackbox.storage.db import init_db  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--latest", type=int, default=5, help="show the newest N events")
    args = parser.parse_args()

    db = load_config()["database"]["path"]
    init_db(db)
    print(f"Database: {db}")
    print(json.dumps(queries.stats(db), indent=2))

    print("\nLatest reading per probe:")
    for m in queries.latest_measurements(db):
        value = f"{m['rtt_ms']} ms" if m["rtt_ms"] is not None else (m["error"] or "")
        print(f"  {m['probe']:<14} {'OK ' if m['ok'] else 'BAD'} {value:<30} "
              f"{m['ts']}  [{m['source']}]")

    print(f"\nNewest {args.latest} events:")
    for e in queries.events(db, limit=args.latest) or []:
        print(f"  {e['ts']}  {e['type']:<12} {e['message']}  [{e['source']}]")


if __name__ == "__main__":
    main()
