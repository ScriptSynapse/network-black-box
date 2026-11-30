import { LAYER_NAMES, clock, duration } from "../utils/format.js";

function seconds(i) {
  if (!i.ended_at) return null;
  return (Date.parse(i.ended_at) - Date.parse(i.started_at)) / 1000;
}

export default function IncidentList({ incidents, selectedId, onSelect, following, onFollow }) {
  return (
    <div className="panel incident-list">
      <div className="panel-head">
        <h2>Incidents</h2>
        {!following && (
          <button className="link" onClick={onFollow}>Follow latest</button>
        )}
      </div>
      {!incidents?.length ? (
        <div className="chart-empty">No incidents recorded.</div>
      ) : (
        <ul>
          {incidents.map((i) => (
            <li
              key={i.id}
              className={`${i.id === selectedId ? "selected" : ""} sev-${i.severity}`}
              onClick={() => onSelect(i.id)}
            >
              <div className="inc-row">
                <b>#{i.id} {LAYER_NAMES[i.likely_layer]}</b>
                {i.status === "open" ? <span className="live">OPEN</span> : null}
              </div>
              <div className="inc-row muted">
                <span>{clock(i.started_at)} · {duration(seconds(i))}</span>
                <span>{i.scenario ? `sim: ${i.scenario}` : i.source}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
