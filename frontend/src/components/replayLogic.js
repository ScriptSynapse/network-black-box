// Pure helpers for the replay player. No React here, so they are easy to test.
// Everything is derived from recorded frames returned by /api/incidents/<id>/replay.

// The connection chain shown in the replay, left to right.
export const CHAIN = [
  { probe: "interface", name: "Wi-Fi" },
  { probe: "gateway", name: "Gateway" },
  { probe: "external_icmp", name: "Internet" },
  { probe: "dns", name: "DNS" },
];

// ok | bad | slow | skipped | unknown for one probe in one frame.
export function probeState(p, thresholds) {
  if (!p) return "unknown";
  if (p.status === "skipped") return "skipped";
  if (!p.ok) return "bad";
  if (p.loss_pct != null && p.loss_pct > (thresholds?.loss_warn_pct ?? 10)) return "slow";
  if (p.rtt_ms != null && thresholds) {
    const limit = { gateway: thresholds.gateway_rtt_warn_ms, external_icmp: thresholds.external_rtt_warn_ms,
      dns: thresholds.dns_slow_ms }[p.probe];
    if (limit && p.rtt_ms > limit) return "slow";
  }
  return "ok";
}

// Internet counts as reachable if ping OR the TCP check worked (ping may be blocked).
export function chainStates(frame, thresholds) {
  return CHAIN.map(({ probe, name }) => {
    let p = frame.probes[probe] ? { ...frame.probes[probe], probe } : null;
    if (probe === "external_icmp" && p && !p.ok && frame.probes.external_tcp?.ok) {
      p = { ...frame.probes.external_tcp, probe: "external_tcp" };
    }
    return { probe, name, data: p, state: probeState(p, thresholds) };
  });
}

// Index of the first frame whose time is >= ts (or the last frame).
export function frameIndexAt(frames, ts) {
  if (!ts) return -1;
  const i = frames.findIndex((f) => f.ts >= ts);
  return i === -1 ? frames.length - 1 : i;
}

// Key moments to mark on the scrubber and announce during playback.
export function keyMoments(replay) {
  const { frames, incident, earliest_anomaly: first, sequence } = replay;
  const opened = sequence.find((s) => s.message.startsWith("Incident opened"));
  const moments = [];
  if (first) moments.push({ kind: "anomaly", index: frameIndexAt(frames, first.ts),
    title: "Earliest observed anomaly", text: first.description, label: first.label });
  moments.push({ kind: "start", index: frameIndexAt(frames, incident.started_at),
    title: "Incident window starts", text: "First cycle with a sustained problem", label: "inferred" });
  if (opened) moments.push({ kind: "opened", index: frameIndexAt(frames, opened.ts),
    title: "Incident detected", text: opened.message, label: opened.label });
  if (incident.ended_at) moments.push({ kind: "end", index: frameIndexAt(frames, incident.ended_at),
    title: "Network recovered", text: "First healthy cycle", label: "inferred" });
  return moments;
}

// All events recorded up to and including frame `index`, oldest first.
export function eventsUpTo(frames, index) {
  return frames.slice(0, index + 1).flatMap((f) => f.events.map((e) => ({ ...e, frameIndex: f.index })));
}

// What the detector had concluded AT this frame: the latest "Incident opened" or
// "Escalated" event so far. null = nothing inferred yet. Never shows a later conclusion early.
export function layerAt(replay, index) {
  let current = null;
  for (const e of eventsUpTo(replay.frames, index)) {
    const ev = e.evidence || {};
    if (e.type === "escalation" && Array.isArray(ev.to)) {
      current = { layer: ev.to[0], severity: ev.to[1], escalated: true };
    } else if (e.origin === "inferred" && ev.likely_layer) {
      current = { layer: ev.likely_layer, severity: ev.severity, escalated: false };
    }
  }
  return current;
}

// One colour per frame for the scrubber strip.
export function frameHealth(frame, thresholds) {
  const states = chainStates(frame, thresholds).map((c) => c.state);
  if (states.includes("bad")) return "bad";
  if (states.includes("slow")) return "slow";
  return "ok";
}
