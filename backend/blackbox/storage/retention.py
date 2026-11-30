"""Rolling history: delete old routine rows, never rows pinned to an incident."""

from datetime import datetime, timedelta, timezone

BATCH = 5000  # delete in batches so the monitor is never blocked for long


def prune(conn, cfg, now=None):
    """Apply retention rules. Returns how many rows were removed."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=cfg["routine_hours"])).isoformat(timespec="milliseconds")
    removed = {"measurements": 0, "events": 0, "incidents": 0}

    for table in ("measurements", "events"):
        while True:
            with conn:
                cur = conn.execute(
                    f"""DELETE FROM {table} WHERE id IN (
                        SELECT id FROM {table}
                        WHERE incident_id IS NULL AND ts < ? LIMIT ?)""",
                    (cutoff, BATCH),
                )
            removed[table] += cur.rowcount
            if cur.rowcount < BATCH:
                break

    # Cap the number of incidents; ON DELETE CASCADE removes their pinned rows.
    with conn:
        cur = conn.execute(
            """DELETE FROM incidents WHERE status = 'resolved' AND id NOT IN (
                   SELECT id FROM incidents ORDER BY started_at DESC LIMIT ?)""",
            (int(cfg["max_incidents"]),),
        )
    removed["incidents"] = cur.rowcount
    return removed
