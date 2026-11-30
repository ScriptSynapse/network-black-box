import { StatePill } from "./Badges.jsx";
import SimulationControl from "./SimulationControl.jsx";
import { LAYER_NAMES, clock } from "../utils/format.js";

// Top bar: title, overall state, Real/Simulated switch, simulation controls.
export default function StatusBar({ status, source, onSourceChange, onSimulationStarted, error }) {
  const state = status?.state || "unknown";
  return (
    <header className="statusbar">
      <div className="brand">
        <span className="brand-mark">◉</span>
        <div>
          <h1>Network Black Box</h1>
          <p>The flight recorder for Wi-Fi</p>
        </div>
      </div>

      <div className="status-center">
        <StatePill state={state} />
        <div className="status-text">
          {status?.likely_layer && <strong>Likely layer: {LAYER_NAMES[status.likely_layer]}</strong>}
          <span>
            {error ? `Backend error: ${error}` : `Updated ${clock(status?.updated_at)}`}
          </span>
        </div>
      </div>

      <div className="status-right">
        <div className="toggle" role="group" aria-label="Data source">
          {["real", "simulated"].map((s) => (
            <button
              key={s}
              className={source === s ? "active" : ""}
              onClick={() => onSourceChange(s)}
            >
              {s === "real" ? "Real network" : "Simulated"}
            </button>
          ))}
        </div>
        <SimulationControl simulation={status?.simulation} onStarted={onSimulationStarted} />
      </div>
    </header>
  );
}
