-- Network Black Box schema, version 1.
-- Timestamps are ISO-8601 UTC text (sorts correctly as text).
-- source = 'real' | 'simulated' on every row so the two can never be mixed up.

CREATE TABLE IF NOT EXISTS incidents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at       TEXT NOT NULL,
    first_anomaly_at TEXT,
    ended_at         TEXT,
    status           TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
    likely_layer     TEXT NOT NULL CHECK (likely_layer IN
                     ('interface', 'gateway', 'external', 'dns', 'degradation')),
    severity         TEXT NOT NULL CHECK (severity IN ('warning', 'failure')),
    summary          TEXT,
    source           TEXT NOT NULL CHECK (source IN ('real', 'simulated')),
    scenario         TEXT
);

CREATE TABLE IF NOT EXISTS measurements (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    probe        TEXT NOT NULL CHECK (probe IN
                 ('interface', 'gateway', 'external_icmp', 'external_tcp', 'dns')),
    target       TEXT,
    ok           INTEGER NOT NULL CHECK (ok IN (0, 1)),
    status       TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('done', 'skipped', 'timeout', 'error')),
    rtt_ms       REAL,
    loss_pct     REAL,
    error        TEXT,
    detail       TEXT,                 -- JSON, e.g. interface name, SSID, individual RTTs
    source       TEXT NOT NULL CHECK (source IN ('real', 'simulated')),
    incident_id  INTEGER REFERENCES incidents(id) ON DELETE CASCADE  -- NULL = routine, prunable
);

CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    type         TEXT NOT NULL CHECK (type IN
                 ('state_change', 'warning', 'failure', 'recovery', 'escalation', 'note')),
    probe        TEXT,
    message      TEXT NOT NULL,
    evidence     TEXT,                 -- JSON: values / measurement ids behind the event
    origin       TEXT NOT NULL CHECK (origin IN ('measured', 'inferred')),
    source       TEXT NOT NULL CHECK (source IN ('real', 'simulated')),
    incident_id  INTEGER REFERENCES incidents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_meas_ts         ON measurements(ts);
CREATE INDEX IF NOT EXISTS idx_meas_probe_ts   ON measurements(probe, ts);
CREATE INDEX IF NOT EXISTS idx_meas_incident   ON measurements(incident_id);
CREATE INDEX IF NOT EXISTS idx_events_ts       ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_incident ON events(incident_id, ts);
CREATE INDEX IF NOT EXISTS idx_incidents_start ON incidents(started_at);
