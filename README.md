# Network Black Box: The Flight Recorder for Wi-Fi

Records network health continuously, preserves the events leading up to a failure,
and reconstructs the incident as a chronological timeline. Runs fully offline on one laptop.

**Status:** Phases 1–10 built. Validation: `python scripts\\validate.py` (automatic) + `MANUAL_TESTS.md` (by hand).

## What it measures (Phase 2)

Every 5 seconds, in parallel, each with a timeout:

| Probe | How | Default target |
| --- | --- | --- |
| interface | default route + psutil; SSID/signal via `netsh` on Windows | active interface |
| gateway | system `ping`, 1 packet | auto-detected gateway |
| external_icmp | system `ping`, 4 packets → latency + packet loss | 1.1.1.1 |
| external_tcp | TCP connect time (works where ping is blocked) | 1.1.1.1:443 |
| dns | dnspython query, bypassing the OS cache | example.com |

Try it without the server (nothing is saved):

```powershell
cd backend
python scripts\probe_cli.py            # 5 cycles
python scripts\probe_cli.py --cycles 0 # until Ctrl+C
```

## What it stores (Phase 3)

`python run.py` starts the API **and** the monitor; every cycle is written to
`data/blackbox.db` (tables `measurements`, `events`, `incidents`).

- Routine rows older than 24 h are deleted every 10 minutes.
- Rows from 2 min before an incident to 1 min after it are pinned and kept.
- At most 200 incidents are kept.

Check what has been stored:

```powershell
python scripts\db_stats.py
```

## Requirements

- Windows 10/11 (primary) or Linux
- Python 3.10+
- Node.js 18+

## Setup (Windows, PowerShell)

```powershell
# Backend
cd network-black-box\backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Frontend (new terminal)
cd network-black-box\frontend
npm install
```

If PowerShell blocks `Activate.ps1`, run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## Run

Terminal 1 (backend, venv active):

```powershell
cd backend
python run.py
```

Terminal 2 (frontend):

```powershell
cd frontend
npm run dev
```

Open http://127.0.0.1:5173 — the page should show **Backend connected**.

## Test

```powershell
cd backend
python -m pytest -v
```

## Incident detection (Phase 4)

Each cycle is checked for symptoms (gateway down/slow, internet down/slow, packet loss,
DNS failing/slow, interface down). Latency uses the median of the last 3 cycles, so normal
Wi-Fi jitter does not raise alarms.

- An incident opens after **3 problem cycles in a row** (start time = first problem cycle).
- It closes after **3 healthy cycles in a row**.
- While open it can only escalate (e.g. degradation -> DNS -> gateway): one outage = one incident.
- Likely layer, checked top-down: interface -> gateway -> external -> DNS -> degradation.
  This is an **inference** from which probes failed, not a physical root cause.

Thresholds are in the `detection` section of `config.yaml`.

## Simulation (Phase 8) and reconstruction (Phase 5)

Simulated scenarios generate fake readings (`source = simulated`) and **never touch the
network**. They use a fixed seed, so every run is identical.

```powershell
python scripts\simulate.py --list
python scripts\simulate.py                       # demo_outage, instantly
python scripts\simulate.py --realtime            # live demo, ~2 minutes
python scripts\simulate.py --scenario dns_failure --frames
python scripts\show_incident.py --list
python scripts\show_incident.py --id 1 --frames  # timeline + replay frames
```

The reconstruction shows: likely layer (inferred) with evidence, the earliest observed
anomaly and its lead time, the numbered sequence, the recovery steps, a summary, and one
replay frame per cycle. Every line is labelled **measured**, **inferred** or **simulated**.

## Validation (Phase 10)

```powershell
cd backend
python scripts\validate.py --real-minutes 10
```

Runs pytest, every simulated scenario (layer, start/end accuracy, detection delay), a 10-minute
false-alarm check, repeated incidents, restart/persistence, API reliability, database growth and
N minutes of **real** probes. Writes `backend/reports/validation_<date>.md` with the measured
results; nothing in it is estimated. The checks that need a person are in `MANUAL_TESTS.md`.

## Configuration

All settings live in `backend/config.yaml`. Environment variables override them:

| Variable | Overrides |
| --- | --- |
| `BLACKBOX_CONFIG` | path to a different config file |
| `BLACKBOX_HOST` | `server.host` |
| `BLACKBOX_PORT` | `server.port` |
| `BLACKBOX_DEBUG` | `server.debug` (`true`/`false`) |
| `BLACKBOX_DB_PATH` | `database.path` |
| `BLACKBOX_LOG_LEVEL` | `logging.level` |
| `BLACKBOX_MONITOR` | `monitor.enabled` (`false` = API only) |
| `VITE_BACKEND_URL` | where the frontend dev server forwards `/api` |

## Dashboard (Phase 7)

Start `python run.py` and `npm run dev`, then open http://127.0.0.1:5173.

- **Status bar**: overall state (Healthy / Degraded / Failure), likely layer, Real/Simulated switch,
  simulation controls.
- **Health cards**: Wi-Fi (name + signal), gateway, internet (latency + loss), DNS.
- **Charts**: latency and packet loss for the last 15 min; incidents shaded red; gaps = probe failed.
- **Incidents** + **reconstructed timeline** (main panel): likely layer and evidence, earliest
  anomaly, numbered sequence, recovery, summary. Every line is labelled MEASURED, INFERRED or SIMULATED.
- **Event history**.

Starting a simulation switches the view to Simulated automatically; switch back with "Real network".

## Incident replay (Phase 9)

Open an incident and click **▶ Replay**. The replay plays the incident **from recorded frames
only**: one frame = one probe cycle that was actually stored.

- **Scrubber**: one cell per frame (green ok · orange degraded · red failed); markers for the
  earliest anomaly (blue), incident start (white), detection (purple) and recovery (green).
- **Connection chain** Laptop → Wi-Fi → Gateway → Internet → DNS shows where the path breaks.
- **Callouts** appear exactly at the key moments; the **event log** fills in as time passes.
- **Likely layer** shows only what the detector had concluded *at that moment*
  (e.g. "degradation" first, then "escalated to local gateway"), never the final answer early.
- Play / pause, step, 0.5×–4× speed (1× = one recorded cycle per second).

## API (Phase 6)

Full documentation: [`backend/API.md`](backend/API.md). Main endpoints:

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/api/status?source=real` | current state, latest probe values, open incident |
| GET | `/api/measurements`, `/api/measurements/series` | history (raw / one point per cycle) |
| GET | `/api/events` | event history |
| GET | `/api/incidents`, `/api/incidents/<id>` | incident list / details |
| GET | `/api/incidents/<id>/timeline`, `/replay` | reconstruction / replay frames |
| GET, POST | `/api/simulation`, `/start`, `/stop` | run simulated scenarios |

## Project structure

```
backend/
  config.yaml          settings
  run.py               starts the server
  blackbox/
    __init__.py        Flask app factory
    config.py          config loading + validation
    logging_setup.py   JSON-line log file + console log
    api/               routes and response format
    models.py          Measurement / Event records
    monitor/           probes, ping parser, gateway detection, cycle engine
    storage/           schema, recorder (writes), queries (reads), retention
    detection/         symptom rules + incident state machine
    reconstruction/    timeline, earliest anomaly, summary, replay frames
    simulation/        scenarios + generator (no real network access)
    pipeline.py        measurements -> detector -> recorder
  scripts/             probe_cli, db_stats, simulate, show_incident
  API.md               endpoint documentation
  tests/               pytest tests
  data/                blackbox.db (created on first run)
  logs/                blackbox.log
frontend/
  vite.config.js       proxies /api to Flask
  src/                 React app: components/, hooks/, api/, utils/, styles/
```

## Safety

The API listens on `127.0.0.1` only. The project never changes network settings;
fault scenarios (Phase 8) are simulated and labelled as such.
