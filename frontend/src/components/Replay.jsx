import { useEffect, useMemo, useState } from "react";
import { getReplay } from "../api/client.js";
import { LabelBadge } from "./Badges.jsx";
import {
  chainStates, eventsUpTo, frameHealth, keyMoments, layerAt,
} from "./replayLogic.js";
import { LAYER_NAMES, clock, ms, offset, pct } from "../utils/format.js";

const SPEEDS = [0.5, 1, 2, 4]; // frames per second
const PHASE_TEXT = { before: "BEFORE INCIDENT", during: "DURING INCIDENT", after: "AFTER RECOVERY" };

// Replays a recorded incident cycle by cycle. Uses only recorded frames from the backend.
// `preloaded` / `startIndex` are only used by tests.
export default function Replay({ incidentId, thresholds, preloaded = null, startIndex = 0 }) {
  const [replay, setReplay] = useState(preloaded);
  const [error, setError] = useState(null);
  const [index, setIndex] = useState(startIndex);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);

  // Load the replay data once per incident.
  useEffect(() => {
    if (preloaded) return;
    setReplay(null); setIndex(0); setPlaying(false); setError(null);
    getReplay(incidentId).then(setReplay).catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incidentId]);

  const frames = replay?.frames || [];
  const last = frames.length - 1;

  // Playback clock: advance one frame every 1/speed seconds; stop at the end.
  useEffect(() => {
    if (!playing) return undefined;
    if (index >= last) { setPlaying(false); return undefined; }
    const id = setTimeout(() => setIndex((i) => Math.min(i + 1, last)), 1000 / speed);
    return () => clearTimeout(id);
  }, [playing, index, last, speed]);

  const moments = useMemo(() => (replay ? keyMoments(replay) : []), [replay]);

  if (error) return <div className="chart-empty">Could not load replay: {error}</div>;
  if (!replay) return <div className="chart-empty">Loading recorded frames…</div>;
  if (!frames.length) return <div className="chart-empty">No recorded frames for this incident.</div>;

  const frame = frames[index];
  const chain = chainStates(frame, thresholds);
  const shownEvents = eventsUpTo(frames, index);
  const newEventIds = new Set(frame.events.map((e) => e.id));
  const reached = moments.filter((m) => m.index <= index);
  const current = moments.filter((m) => m.index === index);
  const known = layerAt(replay, index);
  const sim = replay.data_source === "simulated";

  const play = () => {
    if (index >= last) setIndex(0);
    setPlaying(true);
  };

  return (
    <div className="replay">
      {/* ---- controls ---- */}
      <div className="replay-controls">
        <button className="btn" onClick={playing ? () => setPlaying(false) : play}>
          {playing ? "❚❚ Pause" : index >= last ? "↻ Replay" : "▶ Play"}
        </button>
        <button className="btn-ghost" onClick={() => { setPlaying(false); setIndex(Math.max(0, index - 1)); }}
          disabled={index === 0}>◀ Step</button>
        <button className="btn-ghost" onClick={() => { setPlaying(false); setIndex(Math.min(last, index + 1)); }}
          disabled={index === last}>Step ▶</button>
        <div className="speed">
          {SPEEDS.map((s) => (
            <button key={s} className={s === speed ? "active" : ""} onClick={() => setSpeed(s)}>{s}×</button>
          ))}
        </div>
        <span className="muted replay-pos">
          Frame {index + 1}/{frames.length} · each frame = one recorded probe cycle
        </span>
      </div>

      {/* ---- scrubber: one coloured cell per frame + key moments ---- */}
      <div className="scrubber">
        {frames.map((f) => (
          <button
            key={f.index}
            className={`cell cell-${frameHealth(f, thresholds)} ${f.index === index ? "now" : ""} ${f.index <= index ? "played" : ""}`}
            title={`${clock(f.ts)} (${offset(f.offset_s)})`}
            onClick={() => { setPlaying(false); setIndex(f.index); }}
          />
        ))}
        <div className="scrub-marks">
          {moments.map((m) => (
            <span key={m.kind} className={`mark mark-${m.kind}`}
              style={{ left: `${((m.index + 0.5) / frames.length) * 100}%` }} title={m.title} />
          ))}
        </div>
      </div>

      <div className="replay-grid">
        <div>
          {/* ---- clock + phase ---- */}
          <div className={`replay-clock phase-${frame.phase}`}>
            <span className="big mono">{clock(frame.ts)}</span>
            <span className="mono">{offset(frame.offset_s) || "0s"} from start</span>
            <span className="phase-tag">{PHASE_TEXT[frame.phase]}</span>
            <LabelBadge label={sim ? "simulated" : "measured"} />
          </div>

          {/* ---- connection chain ---- */}
          <div className="chain">
            <div className="node node-ok"><div className="node-name">Laptop</div><div className="node-val">monitor</div></div>
            {chain.map((c) => (
              <div key={c.probe} className="chain-step">
                <div className={`link link-${c.state}`} />
                <div className={`node node-${c.state}`}>
                  <div className="node-name">{c.name}</div>
                  <div className="node-val mono">
                    {c.state === "skipped" ? "not tested" : c.state === "bad" ? "FAILED"
                      : c.data?.rtt_ms != null ? ms(c.data.rtt_ms) : "OK"}
                  </div>
                  {c.probe === "external_icmp" && c.data?.loss_pct != null && c.state !== "skipped" && (
                    <div className="node-sub">loss {pct(c.data.loss_pct)}</div>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* ---- callouts for key moments ---- */}
          <div className="callouts">
            {current.map((m) => (
              <div key={m.kind} className={`callout callout-${m.kind}`}>
                <b>{m.title}</b> {m.text} <LabelBadge label={m.label} />
              </div>
            ))}
          </div>

          {/* ---- what had been inferred AT THIS MOMENT (not the final answer) ---- */}
          <div className={`replay-verdict ${known ? "shown" : ""}`}>
            {known ? (
              <>
                <span className="muted">{known.escalated ? "Escalated to" : "Likely failure layer"}</span>
                <b>{LAYER_NAMES[known.layer]} ({known.severity})</b>
                <LabelBadge label="inferred" />
              </>
            ) : (
              <span className="muted">Likely layer: not yet determined at this point in the recording</span>
            )}
          </div>

          <div className="reached">
            {reached.map((m) => (
              <span key={m.kind} className={`chip chip-${m.kind}`}>✓ {m.title}</span>
            ))}
          </div>
        </div>

        {/* ---- event log, revealed as the replay advances ---- */}
        <div className="replay-log">
          <h3>Recorded events</h3>
          {!shownEvents.length ? (
            <div className="muted">No events yet — the network looked normal here.</div>
          ) : (
            <ol>
              {shownEvents.map((e) => (
                <li key={e.id} className={`${newEventIds.has(e.id) ? "fresh" : ""} ev-${e.type}`}>
                  <span className="mono muted">{offset(e.offset_s) || "0s"}</span>
                  <span className="ev-text">{e.message}</span>
                  <span className="tl-badges">
                    {sim && e.origin === "inferred" && <LabelBadge label="inferred" />}
                    <LabelBadge label={e.label} />
                  </span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </div>
  );
}
