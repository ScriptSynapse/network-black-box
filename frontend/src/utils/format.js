// Display helpers. Timestamps arrive as UTC ISO strings and are shown in local time.

export const clock = (ts) =>
  ts ? new Date(ts).toLocaleTimeString([], { hour12: false }) : "—";

export const dateTime = (ts) =>
  ts ? new Date(ts).toLocaleString([], { hour12: false }) : "—";

export const ms = (v) => (v === null || v === undefined ? "—" : `${Math.round(v)} ms`);

export const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v)}%`);

export const offset = (s) => (s === null || s === undefined ? "" : `${s > 0 ? "+" : ""}${s}s`);

export const duration = (s) => {
  if (s === null || s === undefined) return "ongoing";
  if (s < 60) return `${Math.round(s)} s`;
  return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
};

export const LAYER_NAMES = {
  interface: "Interface / Wi-Fi link",
  gateway: "Local gateway",
  external: "External connectivity",
  dns: "DNS",
  degradation: "General degradation",
};

export const PROBE_NAMES = {
  interface: "Interface",
  gateway: "Gateway",
  external_icmp: "Internet (ping)",
  external_tcp: "Internet (TCP)",
  dns: "DNS",
};
