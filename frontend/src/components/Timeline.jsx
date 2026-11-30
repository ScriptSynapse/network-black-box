import { LabelBadge } from "./Badges.jsx";
import { clock, offset } from "../utils/format.js";

// Builds one ordered list from: earliest anomaly, the incident start, every sequence
// step, the end, and the recovery steps. All of it comes from recorded data.
function buildItems(tl) {
  const items = [];
  const { incident, earliest_anomaly: first, sequence, recovery } = tl;

  if (first && first.ts < incident.started_at) {
    items.push({
      key: "first", ts: first.ts, offset_s: -first.lead_time_s, kind: "anomaly",
      text: `Earliest observed anomaly: ${first.description}`, label: first.label,
    });
  }
  items.push({
    key: "start", ts: incident.started_at, offset_s: 0, kind: "marker",
    text: "Incident window starts (first problem cycle)", label: "inferred",
  });
  sequence.forEach((s) =>
    items.push({ key: `s${s.id}`, ts: s.ts, offset_s: s.offset_s, kind: s.type,
      text: s.message, label: s.label, step: s.step, origin: s.origin }),
  );
  if (recovery.ended_at) {
    items.push({
      key: "end", ts: recovery.ended_at, offset_s: recovery.duration_s, kind: "marker-end",
      text: "Network healthy again (first healthy cycle)", label: "inferred",
    });
  }
  // Measured recovery steps that happened in the same cycle become one line.
  const groups = new Map();
  recovery.steps.forEach((s) => {
    const key = `${s.ts}|${s.origin}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(s);
  });
  groups.forEach((steps) => {
    const s = steps[0];
    items.push({ key: `r${s.id}`, ts: s.ts, offset_s: s.offset_s, kind: "recovery",
      text: steps.map((x) => x.message).join(" · "), label: s.label, origin: s.origin });
  });
  // Stable sort by time; same-time items keep the order above.
  return items
    .map((item, i) => ({ ...item, i }))
    .sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : a.i - b.i));
}

export default function Timeline({ timeline }) {
  const items = buildItems(timeline);
  return (
    <ol className="timeline">
      {items.map((it) => (
        <li key={it.key} className={`tl-item tl-${it.kind} ${it.origin === "inferred" ? "tl-inferred" : ""}`}>
          <div className="tl-time">
            <span>{clock(it.ts)}</span>
            <span className="muted">{offset(it.offset_s)}</span>
          </div>
          <div className="tl-dot" />
          <div className="tl-body">
            <span className="tl-text">
              {it.step ? <b className="tl-step">{it.step}.</b> : null} {it.text}
            </span>
            <span className="tl-badges">
              {it.label === "simulated" && it.origin === "inferred" && <LabelBadge label="inferred" />}
              <LabelBadge label={it.label} />
            </span>
          </div>
        </li>
      ))}
    </ol>
  );
}
