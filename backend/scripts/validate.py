"""Phase 10: run the validation suite and write a test report with ACTUAL results.

Usage (from backend/, venv active):
    python scripts/validate.py                    # everything, incl. 1 minute of real probes
    python scripts/validate.py --real-minutes 10  # longer real false-alarm check
    python scripts/validate.py --skip-real        # no real network probes
Writes reports/validation_<date>_<time>.md. Every number in it is measured on THIS machine.
Simulated checks use temporary databases; your real blackbox.db is not modified.
"""

import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from blackbox import __version__, create_app  # noqa: E402
from blackbox.config import load_config  # noqa: E402
from blackbox.logging_setup import setup_logging  # noqa: E402
from blackbox.monitor.engine import MonitorEngine  # noqa: E402
from blackbox.pipeline import Pipeline  # noqa: E402
from blackbox.reconstruction.timeline import build_timeline  # noqa: E402
from blackbox.simulation.runner import run_simulation  # noqa: E402
from blackbox.simulation.scenarios import SCENARIOS  # noqa: E402
from blackbox.simulation.simulator import run_scenario, scenario_cycles  # noqa: E402
from blackbox.storage import queries  # noqa: E402
from blackbox.storage.db import init_db  # noqa: E402
from blackbox.storage.recorder import Recorder  # noqa: E402

EXPECTED_LAYER = {
    "demo_outage": "gateway", "gateway_failure": "gateway", "dns_failure": "dns",
    "isp_outage": "external", "latency_spike": "degradation", "packet_loss": "degradation",
    "wifi_drop": "interface",
}

results = []  # (section, check, passed: bool | None, detail)


def record(section, check, passed, detail=""):
    results.append((section, check, passed, detail))
    mark = {True: "PASS", False: "FAIL", None: "INFO"}[passed]
    print(f"  [{mark}] {check}" + (f" - {detail}" if detail else ""))


def fresh_config(tmp, name):
    cfg = load_config()
    cfg["database"]["path"] = str(Path(tmp) / f"{name}.db")
    cfg["logging"]["file"] = str(Path(tmp) / "validate.log")
    cfg["logging"]["level"] = "ERROR"
    init_db(cfg["database"]["path"])
    return cfg


def secs(a, b):
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 1)


# ------------------------------------------------------------------ 1. unit tests
def run_pytest():
    print("\n1. Automated unit/integration tests (pytest)")
    start = time.monotonic()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                          cwd=BACKEND, capture_output=True, text=True)
    summary = (proc.stdout.strip().splitlines() or ["no output"])[-1]
    record("Unit tests", "pytest suite", proc.returncode == 0,
           f"{summary} ({time.monotonic() - start:.1f} s)")


# ------------------------------------------------------------------ 2. scenarios
def scenario_checks(tmp):
    print("\n2. Detection + timeline accuracy, one simulated scenario at a time")
    rows = []
    for name, expected in EXPECTED_LAYER.items():
        cfg = fresh_config(tmp, f"sc_{name}")
        interval = cfg["simulation"]["interval_s"]
        cycles = list(scenario_cycles(name, interval))
        # Where the scripted fault begins and ends (in cycles), from the scenario itself.
        fault_i = next(i for i, (ph, _, _) in enumerate(cycles) if ph != "normal")
        rec_i = next(i for i, (ph, _, _) in enumerate(cycles) if ph == "recovery")
        t0 = time.monotonic()
        ids = run_simulation(cfg, name)
        elapsed_ms = (time.monotonic() - t0) * 1000
        db = cfg["database"]["path"]

        if len(ids) != 1:
            record("Scenarios", f"{name}: exactly one incident", False, f"got {len(ids)}")
            continue
        tl = build_timeline(db, ids[0], cfg["detection"])
        inc = tl["incident"]
        first_ts = tl["frames"][0]["ts"]
        # Frames start at most pre_incident_s before the start; map cycle index -> ts.
        all_ts = [m["ts"] for m in queries.measurements(db, probe="interface", limit=5000)]
        fault_ts, recov_ts = all_ts[fault_i], all_ts[rec_i]
        opened = next(e for e in tl["events"] if e["message"].startswith("Incident opened"))
        closed = next((e for e in tl["events"] if e["message"].startswith("Network recovered")), None)

        layer_ok = inc["likely_layer"] == expected
        start_err = secs(fault_ts, inc["started_at"])
        end_err = secs(recov_ts, inc["ended_at"]) if inc["ended_at"] else None
        detect_delay = secs(fault_ts, opened["ts"])
        recover_delay = secs(recov_ts, closed["ts"]) if closed else None
        offsets = [s["offset_s"] for s in tl["sequence"]]
        ordered = offsets == sorted(offsets)
        anomaly_ok = tl["earliest_anomaly"] is None or tl["earliest_anomaly"]["ts"] <= inc["started_at"]
        labels_ok = {e["label"] for e in tl["events"]} == {"simulated"}

        # Allowed lag = one detection window: latency is a 3-cycle median and loss a 3-cycle
        # mean, so a boundary can be seen up to window_cycles * interval late, never early.
        tol = cfg["detection"]["window_cycles"] * interval
        timing_ok = (0 <= start_err <= tol and end_err is not None and 0 <= end_err <= tol)
        ok = (layer_ok and timing_ok and ordered and anomaly_ok and labels_ok
              and first_ts <= inc["started_at"])
        rows.append((name, expected, inc["likely_layer"], start_err, end_err, detect_delay,
                     recover_delay, len(tl["sequence"]), ok, round(elapsed_ms)))
        record("Scenarios", f"{name}", ok,
               f"layer {inc['likely_layer']} (expected {expected}), start error {start_err:g} s, "
               f"end error {end_err:g} s, detected after {detect_delay:g} s")
    return rows


def false_alarm_sim(tmp):
    print("\n3. False alerts: 10 min of simulated normal hotspot jitter")
    cfg = fresh_config(tmp, "jitter")
    ids = run_simulation(cfg, "normal_jitter")
    n = len(list(scenario_cycles("normal_jitter", cfg["simulation"]["interval_s"])))
    events = queries.events(cfg["database"]["path"], limit=2000)
    warnings = sum(1 for e in events if e["type"] in ("warning", "failure"))
    record("False alerts", "simulated jitter -> incidents", len(ids) == 0,
           f"{len(ids)} incidents in {n} cycles; {warnings} individual warning events logged")
    return cfg


def repeated_incidents(tmp):
    print("\n4. Repeated incidents in one continuous stream")
    cfg = fresh_config(tmp, "repeat")
    db = cfg["database"]["path"]
    rec = Recorder(db, cfg["retention"])
    pipe = Pipeline(rec, cfg["detection"], db, source="simulated", scenario="repeat")
    interval = cfg["simulation"]["interval_s"]
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    for k, name in enumerate(("gateway_failure", "dns_failure", "gateway_failure")):
        n = len(list(scenario_cycles(name, interval)))
        run_scenario(name, pipe.on_cycle, interval_s=interval, seed=k,
                     start=start + timedelta(seconds=k * (n + 2) * interval))
    rec.close()
    layers = [i["likely_layer"] for i in reversed(queries.incidents(db, source="simulated"))]
    record("Repeated incidents", "3 outages -> 3 separate incidents", layers == ["gateway", "dns", "gateway"],
           f"got {layers}")


# ------------------------------------------------------------------ 5. persistence
def persistence(tmp):
    print("\n5. Database persistence and application restart")
    cfg = fresh_config(tmp, "persist")
    db = cfg["database"]["path"]
    ids = run_simulation(cfg, "dns_failure")
    before = (queries.stats(db), build_timeline(db, ids[0], cfg["detection"])["summary"])
    app = create_app(cfg)  # a new app process-equivalent reading the same file
    with app.test_client() as c:
        tl = c.get(f"/api/incidents/{ids[0]}/timeline").get_json()["data"]
    after = (queries.stats(db), tl["summary"])
    same = before[0]["measurements"] == after[0]["measurements"] and before[1] == after[1]
    record("Persistence", "incident + timeline identical after restart", same,
           f"{after[0]['measurements']} measurements, {after[0]['incidents']} incident(s)")

    # Restart while an incident is open
    rec = Recorder(db, cfg["retention"])
    open_id = rec.create_incident(datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                                  "gateway", "failure", source="real")
    rec.close()
    rec2 = Recorder(db, cfg["retention"])
    closed = rec2.close_stale_incidents()
    rec2.close()
    record("Persistence", "incident left open by a crash is closed on restart",
           closed == [open_id], f"closed {closed}")


# ------------------------------------------------------------------ 6. API
def api_reliability(cfg):
    print("\n6. API reliability (20 requests per endpoint)")
    app = create_app(cfg)
    db = cfg["database"]["path"]
    incident = (queries.incidents(db, limit=1) or [{"id": 1}])[0]["id"]
    endpoints = ["/api/health", "/api/status?source=simulated", "/api/measurements?minutes=60",
                 "/api/measurements/series?source=simulated&minutes=60", "/api/events",
                 "/api/incidents", f"/api/incidents/{incident}", f"/api/incidents/{incident}/timeline",
                 f"/api/incidents/{incident}/replay", "/api/simulation"]
    rows = []
    with app.test_client() as c:
        for url in endpoints:
            times, codes = [], []
            for _ in range(20):
                t = time.perf_counter()
                res = c.get(url)
                times.append((time.perf_counter() - t) * 1000)
                codes.append(res.status_code)
            ok = all(code == 200 for code in codes)
            rows.append((url, ok, round(statistics.median(times), 1), round(max(times), 1)))
            record("API", url, ok, f"median {statistics.median(times):.1f} ms, max {max(times):.1f} ms")
        bad = {"/api/measurements?minutes=0": 400, "/api/incidents/99999": 404,
               "/api/status?source=fake": 400}
        for url, want in bad.items():
            res = c.get(url)
            body = res.get_json()
            record("API", f"invalid input {url}", res.status_code == want and body["ok"] is False,
                   f"HTTP {res.status_code}, code '{body['error']['code']}'")
    return rows


# ------------------------------------------------------------------ 7. growth
def db_growth(cfg_jitter):
    print("\n7. Database growth")
    db = cfg_jitter["database"]["path"]
    st = queries.stats(db)
    cycles = st["measurements"] / 5
    per_cycle = st["size_mb"] * 1e6 / cycles if cycles else 0
    per_day = per_cycle * (86400 / load_config()["monitor"]["interval_s"]) / 1e6
    record("Storage", "size per probe cycle", None, f"{per_cycle:.0f} bytes ({int(cycles)} cycles measured)")
    record("Storage", "projected 24 h size (routine data is pruned after 24 h)", per_day < 50,
           f"{per_day:.1f} MB (target < 50 MB)")


# ------------------------------------------------------------------ 8. real network
def real_probes(minutes):
    print(f"\n8. REAL network probes for {minutes:g} minute(s) (nothing written to your database)")
    cfg = load_config()
    det_cfg = cfg["detection"]
    engine = MonitorEngine(cfg["monitor"])
    from blackbox.detection.detector import Detector
    det = Detector(det_cfg)
    stats = {p: {"ok": 0, "n": 0, "rtt": []} for p in ("gateway", "external_icmp", "external_tcp", "dns")}
    durations, opened, iface = [], 0, {}
    end = time.monotonic() + minutes * 60
    try:
        while time.monotonic() < end:
            t = time.monotonic()
            ms, _ = engine.run_cycle()
            durations.append(time.monotonic() - t)
            d = det.process(ms)
            opened += 1 if d.open else 0
            iface = ms[0].detail or iface
            for m in ms[1:]:
                s = stats[m.probe]
                if m.status != "skipped":
                    s["n"] += 1
                    s["ok"] += int(m.ok)
                    if m.ok and m.rtt_ms is not None:
                        s["rtt"].append(m.rtt_ms)
            time.sleep(max(0, engine.interval_s - (time.monotonic() - t)))
    except KeyboardInterrupt:
        print("  (stopped early)")
    finally:
        engine.stop()
    rows = []
    record("Real network", "connection", None,
           f"interface {iface.get('interface')}, SSID {iface.get('ssid', 'n/a')}, "
           f"signal {iface.get('signal_pct', 'n/a')}%")
    for probe, s in stats.items():
        rate = 100 * s["ok"] / s["n"] if s["n"] else 0
        med = statistics.median(s["rtt"]) if s["rtt"] else None
        p95 = sorted(s["rtt"])[int(0.95 * (len(s["rtt"]) - 1))] if s["rtt"] else None
        rows.append((probe, s["n"], round(rate, 1), med, p95))
        record("Real network", f"{probe} success rate", None,
               f"{rate:.1f}% of {s['n']}, median {med if med is None else round(med, 1)} ms, "
               f"95th pct {p95 if p95 is None else round(p95, 1)} ms")
    if durations:
        record("Real network", "probe cycle duration", max(durations) < cfg["monitor"]["interval_s"],
               f"median {statistics.median(durations):.2f} s, max {max(durations):.2f} s "
               f"(must stay under the {cfg['monitor']['interval_s']} s interval)")
    record("Real network", "incidents opened during a normal period", None,
           f"{opened} (0 expected if the network really was fine)")
    return rows


# ------------------------------------------------------------------ report
def write_report(scenario_rows, api_rows, real_rows, args):
    out_dir = BACKEND / "reports"
    out_dir.mkdir(exist_ok=True)
    now = datetime.now()
    path = out_dir / f"validation_{now:%Y-%m-%d_%H%M}.md"
    passed = sum(1 for r in results if r[2] is True)
    failed = sum(1 for r in results if r[2] is False)
    lines = [
        "# Network Black Box: validation results",
        "",
        f"- Run at: {now:%Y-%m-%d %H:%M} (local time)",
        f"- Machine: {platform.system()} {platform.release()}, Python {platform.python_version()}, "
        f"app version {__version__}",
        f"- Checks: **{passed} passed, {failed} failed** "
        f"({sum(1 for r in results if r[2] is None)} informational)",
        "- Simulated checks ran on temporary databases. Real-network numbers were measured live.",
        "",
        "## Scenario results (simulated faults)",
        "",
        "| Scenario | Expected layer | Detected layer | Start error (s) | End error (s) "
        "| Detected after (s) | Recovery confirmed after (s) | Timeline steps | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in scenario_rows:
        lines.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]:g} | {r[4]:g} | {r[5]:g} | "
                     f"{r[6] if r[6] is not None else '-'} | {r[7]} | {'PASS' if r[8] else 'FAIL'} |")
    det = load_config()["detection"]
    tol = det["window_cycles"] * load_config()["simulation"]["interval_s"]
    lines += ["", "Start/end error = how long after the scripted fault began/ended the system placed "
              "the incident start/end. **Pass rule:** never early (error >= 0) and at most one "
              f"detection window late (<= {tol:g} s = {det['window_cycles']} cycles), plus the "
              "correct layer, a chronological timeline, an earliest anomaly at or before the start, "
              "and every row labelled simulated. Gradual scenarios (demo_outage, latency_spike) "
              "start below the thresholds, so some lag there is expected. 'Detected after' includes "
              f"the deliberate {det['open_after_cycles']}-cycle confirmation rule.", ""]
    if real_rows:
        lines += ["## Real network measurements", "",
                  "| Probe | Samples | Success % | Median RTT (ms) | 95th pct RTT (ms) |",
                  "| --- | --- | --- | --- | --- |"]
        for r in real_rows:
            fmt = lambda v: "-" if v is None else f"{v:.1f}"  # noqa: E731
            lines.append(f"| {r[0]} | {r[1]} | {r[2]} | {fmt(r[3])} | {fmt(r[4])} |")
        lines.append("")
    lines += ["## API response times (Flask test client, 20 requests each)", "",
              "| Endpoint | All HTTP 200 | Median (ms) | Max (ms) |", "| --- | --- | --- | --- |"]
    for r in api_rows:
        lines.append(f"| `{r[0]}` | {'yes' if r[1] else 'NO'} | {r[2]} | {r[3]} |")
    lines += ["", "## All checks", "", "| Area | Check | Result | Detail |", "| --- | --- | --- | --- |"]
    for sec, check, ok, detail in results:
        lines.append(f"| {sec} | {check} | {({True: 'PASS', False: 'FAIL', None: 'info'})[ok]} | {detail} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / path.with_suffix(".json").name).write_text(
        json.dumps([{"area": a, "check": c, "passed": p, "detail": d} for a, c, p, d in results],
                   indent=2), encoding="utf-8")
    return path, passed, failed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--real-minutes", type=float, default=1.0)
    parser.add_argument("--skip-real", action="store_true")
    parser.add_argument("--skip-pytest", action="store_true")
    args = parser.parse_args()
    setup_logging({**load_config()["logging"], "level": "ERROR"})
    print("Network Black Box - validation run. Results are measured, not estimated.")

    # ignore_cleanup_errors: Windows may still hold the temp log file open at exit.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        if not args.skip_pytest:
            run_pytest()
        scenario_rows = scenario_checks(tmp)
        cfg_jitter = false_alarm_sim(tmp)
        repeated_incidents(tmp)
        persistence(tmp)
        cfg_api = fresh_config(tmp, "api")
        run_simulation(cfg_api, "demo_outage")
        api_rows = api_reliability(cfg_api)
        db_growth(cfg_jitter)
        real_rows = [] if args.skip_real else real_probes(args.real_minutes)
        path, passed, failed = write_report(scenario_rows, api_rows, real_rows, args)

    print(f"\n{passed} passed, {failed} failed. Report written to: {path}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
