# Network Black Box API

Base URL: `http://127.0.0.1:5000/api` (localhost only).

Every response has one of two shapes:

```json
{ "ok": true,  "data": ... }
{ "ok": false, "error": { "code": "invalid_parameter", "message": "'minutes' must be between 1 and 1440" } }
```

| HTTP | `error.code` | When |
| --- | --- | --- |
| 400 | `invalid_parameter` | a query parameter or JSON field is missing or out of range |
| 404 | `not_found` | unknown incident id or URL |
| 405 | `method_not_allowed` | e.g. POST to a GET endpoint |
| 409 | `conflict` | a simulation is already running |
| 500 | `internal_error` | unexpected server error (details only in the log file) |

Timestamps are ISO-8601 UTC strings. `source` is always `real` or `simulated`.
Event `origin` is `measured` (seen in probe results) or `inferred` (concluded by the detector).

---

## Status

### `GET /health`
Version, server time, database status, monitor cycle count.

### `GET /status?source=real`
| Param | Default | Allowed |
| --- | --- | --- |
| `source` | `real` | `real`, `simulated` |

Returns `state` (`healthy`, `warning`, `failure`, `stale` = no fresh data, `unknown` = no data yet),
`likely_layer`, the newest reading per probe (`probes`), Wi-Fi details (`link`: interface,
gateway, ssid, signal_pct), the `open_incident` for that source, monitor and simulation status.

## History

### `GET /measurements`
Raw measurement rows, oldest first.

| Param | Default | Allowed |
| --- | --- | --- |
| `minutes` | 15 | 1–1440 |
| `probe` | all | `interface`, `gateway`, `external_icmp`, `external_tcp`, `dns` |
| `source` | all | `real`, `simulated` |
| `limit` | 1000 | 1–5000 (newest rows kept) |

### `GET /measurements/series`
One point per probe cycle, for charts. Params: `minutes` (15, 1–1440), `source` (`real`).

```json
{ "source": "real",
  "points": [{ "ts": "...", "gateway_rtt": 4.0, "gateway_ok": true, "external_rtt": 31.5,
               "external_ok": true, "loss_pct": 0.0, "tcp_rtt": 40.2, "tcp_ok": true,
               "dns_rtt": 7.1, "dns_ok": true, "interface_ok": true }],
  "incidents": [{ "id": 3, "started_at": "...", "ended_at": "...", "likely_layer": "dns", ... }],
  "thresholds": { "gateway_rtt_warn_ms": 100, ... } }
```
An `*_rtt` of `null` means the probe failed or was skipped; no value is invented.

### `GET /events`
Newest first. Params: `minutes` (60, 1–1440), `type` (`state_change`, `warning`, `failure`,
`recovery`, `escalation`, `note`), `source`, `limit` (200, 1–2000).

## Incidents

### `GET /incidents`
Newest first. Params: `status` (`open`, `resolved`), `source`, `limit` (50, 1–200).

### `GET /incidents/<id>`
The incident row plus `counts` of pinned measurements and events.

### `GET /incidents/<id>/timeline`
The reconstruction:
- `classification`: likely layer, explanation and peak evidence (label `inferred`)
- `earliest_anomaly`: first abnormal reading and `lead_time_s` before the start
- `sequence`: numbered steps, each with `offset_s` and a `label` (measured / inferred / simulated)
- `recovery`: `ended_at`, `duration_s`, `steps`
- `events`, `summary`, `window`

### `GET /incidents/<id>/replay`
The same as `timeline`, plus `frames`: one snapshot per probe cycle (`ts`, `offset_s`, `phase` =
before/during/after, `probes`, `events`). Built from recorded data only.

## Simulation (never touches the real network)

### `GET /simulation`
Available `scenarios` (name, title, duration, phases) and the current run `status`.

### `POST /simulation/start`
Body must be JSON (`Content-Type: application/json`):

```json
{ "scenario": "demo_outage", "realtime": true, "interval_s": 5 }
```
| Field | Required | Allowed |
| --- | --- | --- |
| `scenario` | yes | a name from `GET /simulation` |
| `realtime` | no (true) | `true` = live speed, `false` = instant |
| `interval_s` | no (config) | 1–10 |

`202` with the run status, `409` if one is already running.

### `POST /simulation/stop`
Body `{}`. Stops the current run after its current cycle.
