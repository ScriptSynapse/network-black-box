// Small wrapper around fetch. Every backend response has the shape
// { ok: true, data } or { ok: false, error: { code, message } }.

const TIMEOUT_MS = 8000;

async function request(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`/api${path}`, { ...options, signal: controller.signal });
    let body;
    try {
      body = await res.json();
    } catch {
      throw new Error(`Backend returned non-JSON (HTTP ${res.status}). Is Flask running?`);
    }
    if (!body.ok) throw new Error(body.error?.message || `HTTP ${res.status}`);
    return body.data;
  } catch (err) {
    if (err.name === "AbortError") throw new Error("Backend did not respond in time.");
    if (err instanceof TypeError) throw new Error("Cannot reach the backend. Is run.py running?");
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export const apiGet = (path) => request(path);

export const apiPost = (path, body = {}) =>
  request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const getHealth = () => apiGet("/health");
export const getStatus = (source) => apiGet(`/status?source=${source}`);
export const getSeries = (source, minutes) =>
  apiGet(`/measurements/series?source=${source}&minutes=${minutes}`);
export const getEvents = (source) => apiGet(`/events?source=${source}&minutes=1440&limit=100`);
export const getIncidents = (source) => apiGet(`/incidents?source=${source}&limit=50`);
export const getTimeline = (id) => apiGet(`/incidents/${id}/timeline`);
export const getReplay = (id) => apiGet(`/incidents/${id}/replay`);
export const getSimulation = () => apiGet("/simulation");
export const startSimulation = (scenario, intervalS) =>
  apiPost("/simulation/start", { scenario, realtime: true, interval_s: intervalS });
export const stopSimulation = () => apiPost("/simulation/stop");
