// Small reusable labels.

// measured / inferred / simulated: shown on every timeline line and event.
export function LabelBadge({ label }) {
  return <span className={`badge badge-${label}`}>{label}</span>;
}

// healthy / warning / failure / stale / unknown
const STATE_TEXT = {
  healthy: "HEALTHY",
  warning: "DEGRADED",
  failure: "FAILURE",
  stale: "NO LIVE DATA",
  unknown: "WAITING FOR DATA",
};

export function StatePill({ state }) {
  return <span className={`pill pill-${state}`}>{STATE_TEXT[state] || state}</span>;
}

export function TypeBadge({ type }) {
  return <span className={`type type-${type}`}>{type.replace("_", " ")}</span>;
}
