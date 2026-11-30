import {
  Area, AreaChart, CartesianGrid, Legend, Line, LineChart, ReferenceArea, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { clock } from "../utils/format.js";

// Chart colours (match app.css)
const C = {
  gateway: "#4cc9f0",
  external: "#b388ff",
  dns: "#ffd166",
  loss: "#ff6b6b",
  incident: "#ff6b6b",
  grid: "#1f2a37",
  axis: "#8b98a5",
};

// API points -> chart rows with a numeric time axis. Failed probes stay null (a gap).
function toRows(points) {
  return (points || []).map((p) => ({
    t: Date.parse(p.ts),
    gateway: p.gateway_rtt,
    external: p.external_rtt,
    dns: p.dns_rtt,
    loss: p.loss_pct,
  }));
}

// Shaded bands for incidents inside the visible window.
function incidentBands(incidents, rows) {
  if (!rows.length) return [];
  const first = rows[0].t;
  const last = rows[rows.length - 1].t;
  return (incidents || [])
    .map((i) => ({
      id: i.id,
      x1: Math.max(Date.parse(i.started_at), first),
      x2: i.ended_at ? Math.min(Date.parse(i.ended_at), last) : last,
    }))
    .filter((b) => b.x2 > b.x1);
}

const axisProps = {
  stroke: C.axis,
  tick: { fill: C.axis, fontSize: 11 },
};

function TimeAxis() {
  return (
    <XAxis
      dataKey="t"
      type="number"
      scale="time"
      domain={["dataMin", "dataMax"]}
      tickFormatter={(t) => clock(new Date(t).toISOString())}
      minTickGap={40}
      {...axisProps}
    />
  );
}

const tooltipProps = {
  labelFormatter: (t) => clock(new Date(t).toISOString()),
  contentStyle: { background: "#0f141b", border: "1px solid #2a3646", borderRadius: 8 },
  labelStyle: { color: "#e6edf3" },
};

function Empty({ text }) {
  return <div className="chart-empty">{text}</div>;
}

export function LatencyChart({ series, source }) {
  const rows = toRows(series?.points);
  const bands = incidentBands(series?.incidents, rows);
  const th = series?.thresholds || {};
  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Latency</h2>
        <span className="muted">gaps = probe failed · red band = incident</span>
      </div>
      {rows.length < 2 ? (
        <Empty text={source === "simulated" ? "Run a simulation to see data." : "Collecting measurements…"} />
      ) : (
        <ResponsiveContainer width="100%" height={240}>
          <LineChart data={rows} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={C.grid} strokeDasharray="3 3" />
            {TimeAxis()}
            <YAxis unit=" ms" width={64} {...axisProps} />
            <Tooltip {...tooltipProps} formatter={(v) => (v == null ? "failed" : `${v} ms`)} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {bands.map((b) => (
              <ReferenceArea key={b.id} x1={b.x1} x2={b.x2} fill={C.incident} fillOpacity={0.12} />
            ))}
            {th.gateway_rtt_warn_ms && (
              <ReferenceLine y={th.gateway_rtt_warn_ms} stroke={C.gateway} strokeDasharray="4 4"
                strokeOpacity={0.5} />
            )}
            <Line type="monotone" dataKey="gateway" name="Gateway" stroke={C.gateway} dot={false}
              strokeWidth={2} isAnimationActive={false} />
            <Line type="monotone" dataKey="external" name="Internet (1.1.1.1)" stroke={C.external}
              dot={false} strokeWidth={2} isAnimationActive={false} />
            <Line type="monotone" dataKey="dns" name="DNS" stroke={C.dns} dot={false}
              strokeWidth={1.5} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}

export function LossChart({ series }) {
  const rows = toRows(series?.points);
  const bands = incidentBands(series?.incidents, rows);
  const th = series?.thresholds || {};
  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Packet loss</h2>
        <span className="muted">to external host, per cycle</span>
      </div>
      {rows.length < 2 ? (
        <Empty text="No data yet." />
      ) : (
        <ResponsiveContainer width="100%" height={160}>
          <AreaChart data={rows} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={C.grid} strokeDasharray="3 3" />
            {TimeAxis()}
            <YAxis unit="%" domain={[0, 100]} width={64} {...axisProps} />
            <Tooltip {...tooltipProps} formatter={(v) => (v == null ? "not measured" : `${v}%`)} />
            {bands.map((b) => (
              <ReferenceArea key={b.id} x1={b.x1} x2={b.x2} fill={C.incident} fillOpacity={0.12} />
            ))}
            {th.loss_warn_pct && (
              <ReferenceLine y={th.loss_warn_pct} stroke={C.loss} strokeDasharray="4 4" strokeOpacity={0.5} />
            )}
            <Area type="stepAfter" dataKey="loss" name="Loss" stroke={C.loss} fill={C.loss}
              fillOpacity={0.25} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}
