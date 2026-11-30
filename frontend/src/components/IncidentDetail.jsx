import { LabelBadge } from "./Badges.jsx";
import { useState } from "react";
import Timeline from "./Timeline.jsx";
import Replay from "./Replay.jsx";
import { LAYER_NAMES, PROBE_NAMES, clock, dateTime, duration, ms, pct } from "../utils/format.js";

// The main panel: what happened, the likely layer + evidence, and the reconstructed timeline.
export default function IncidentDetail({ timeline, error, thresholds }) {
  const [tab, setTab] = useState("timeline");
  if (error) return <div className="panel"><div className="chart-empty">{error}</div></div>;
  if (!timeline) {
    return (
      <div className="panel detail">
        <div className="chart-empty">Select an incident to see its reconstruction.</div>
      </div>
    );
  }

  const { incident, classification: cls, earliest_anomaly: first, recovery } = timeline;
  const simulated = timeline.data_source === "simulated";

  return (
    <div className={`panel detail ${simulated ? "is-simulated" : ""}`}>
      {simulated && (
        <div className="sim-banner">
          SIMULATED INCIDENT · scenario “{incident.scenario}” · no real network was affected
        </div>
      )}

      <div className="detail-head">
        <div>
          <h2>Incident #{incident.id}</h2>
          <span className="muted">
            {dateTime(incident.started_at)} → {incident.ended_at ? clock(incident.ended_at) : "ongoing"}
            {" · "}{duration(recovery.duration_s)}
          </span>
        </div>
        <div className="detail-actions">
          <div className="toggle" role="tablist">
            <button className={tab === "timeline" ? "active" : ""} onClick={() => setTab("timeline")}>
              Timeline
            </button>
            <button className={tab === "replay" ? "active" : ""} onClick={() => setTab("replay")}>
              ▶ Replay
            </button>
          </div>
          <span className={`live ${incident.status === "open" ? "" : "resolved"}`}>
            {incident.status === "open" ? "OPEN" : "RESOLVED"}
          </span>
        </div>
      </div>

      {tab === "replay" ? (
        <Replay incidentId={incident.id} thresholds={thresholds} />
      ) : (
      <>

      <div className="detail-grid">
        <div className="detail-cards">
          <div className={`verdict sev-${cls.severity}`}>
            <div className="verdict-top">
              <span className="muted">Likely failure layer</span>
              <LabelBadge label="inferred" />
            </div>
            <div className="verdict-layer">{LAYER_NAMES[cls.likely_layer]}</div>
            <div className="muted">{cls.severity}</div>
            <p>{cls.explanation}</p>
          </div>

          <div className="first-anomaly">
            <div className="verdict-top">
              <span className="muted">Earliest observed anomaly</span>
              {first && <LabelBadge label={first.label} />}
            </div>
            {first ? (
              <>
                <div className="anomaly-what">{first.description}</div>
                <div className="muted">
                  {clock(first.ts)} ·{" "}
                  {first.lead_time_s > 0 ? `${first.lead_time_s} s before the incident started` : "at the start"}
                </div>
              </>
            ) : (
              <div className="muted">No abnormal reading before the start was recorded.</div>
            )}
          </div>

          {cls.evidence && (
            <div className="evidence">
              <div className="verdict-top">
                <span className="muted">Evidence at worst moment ({clock(cls.evidence.ts)})</span>
                <LabelBadge label={simulated ? "simulated" : "measured"} />
              </div>
              <table>
                <tbody>
                  {Object.entries(cls.evidence.probes).map(([probe, v]) => (
                    <tr key={probe}>
                      <td>{PROBE_NAMES[probe]}</td>
                      <td className={v.status === "skipped" ? "muted" : v.ok ? "ok" : "bad"}>
                        {v.status === "skipped" ? "skipped" : v.ok ? "OK" : "FAILED"}
                      </td>
                      <td className="muted">
                        {v.ok ? ms(v.rtt_ms) : v.error}
                        {probe === "external_icmp" && v.loss_pct != null ? ` · loss ${pct(v.loss_pct)}` : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="detail-timeline">
          <h3>Reconstructed timeline</h3>
          <Timeline timeline={timeline} />
        </div>
      </div>

      <div className="summary">
        <span className="muted">Summary</span>
        <p>{timeline.summary}</p>
      </div>
      </>
      )}
    </div>
  );
}
