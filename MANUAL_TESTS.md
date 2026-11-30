# Manual tests (Phase 10)

These need a person: real Wi-Fi changes and the browser. Use **your own hotspot only**;
never disturb college or shared networks. Write what you actually saw in the Result column.

Setup: terminal 1 `cd backend` → `python run.py`, terminal 2 `cd frontend` → `npm run dev`,
browser at http://127.0.0.1:5173 on **Real network**.

| # | Test | Steps | Expected | Result (what you saw) |
| --- | --- | --- | --- | --- |
| M1 | Normal operation | Leave everything running for 10 min, don't touch Wi-Fi | Pill stays HEALTHY, 0 real incidents | |
| M2 | Real Wi-Fi drop + recovery | Turn the phone hotspot OFF for ~30 s, then ON; wait 30 s | One REAL incident, layer *Interface / Wi-Fi link*, recovery recorded, labels MEASURED/INFERRED | |
| M3 | Replay of the real incident | Open the M2 incident → ▶ Replay → Play | Chain breaks at Wi-Fi, then recovers; no SIMULATED labels | |
| M4 | Restart during an incident | Hotspot OFF, wait for the OPEN incident, press Ctrl+C in terminal 1, hotspot ON, start `python run.py` again | Old incident shows RESOLVED with a note "Monitoring stopped while this incident was open" | |
| M5 | Simulation from the dashboard | Run `demo_outage` from the top bar, watch until the end | View switches to Simulated; DEGRADED → FAILURE → HEALTHY; one incident; Real view unchanged | |
| M6 | Backend down | Ctrl+C the backend for 20 s, then restart it | Dashboard shows an error / NO LIVE DATA, does not crash, recovers by itself | |
| M7 | Dashboard stability | Keep the page open 10 min; press F12 → Console | No red errors in the console; page stays responsive | |

Optional (only if easy): **M8 gateway failure**: connect the laptop to the hotspot, then on the
phone turn off *mobile data* only (hotspot stays on). Expected: gateway answers, internet fails →
*External connectivity* incident.
