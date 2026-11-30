import { LabelBadge, TypeBadge } from "./Badges.jsx";
import { clock } from "../utils/format.js";

// Recent events (newest first) for the selected data source.
export default function EventHistory({ events }) {
  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Event history</h2>
        <span className="muted">last 24 h · newest first</span>
      </div>
      {!events?.length ? (
        <div className="chart-empty">No events yet. Events appear when something changes.</div>
      ) : (
        <div className="events-scroll">
          <table className="events">
            <tbody>
              {events.map((e) => (
                <tr key={e.id}>
                  <td className="mono">{clock(e.ts)}</td>
                  <td><TypeBadge type={e.type} /></td>
                  <td>{e.message}</td>
                  <td className="muted">{e.incident_id ? `#${e.incident_id}` : ""}</td>
                  <td><LabelBadge label={e.source === "simulated" ? "simulated" : e.origin} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
