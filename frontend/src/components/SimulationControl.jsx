import { useEffect, useState } from "react";
import { getSimulation, startSimulation, stopSimulation } from "../api/client.js";

// Pick a scenario and play it live. Runs on the backend; never touches the real network.
export default function SimulationControl({ simulation, onStarted }) {
  const [scenarios, setScenarios] = useState([]);
  const [choice, setChoice] = useState("demo_outage");
  const [message, setMessage] = useState(null);

  useEffect(() => {
    getSimulation()
      .then((d) => setScenarios(d.scenarios))
      .catch((e) => setMessage(e.message));
  }, []);

  const running = simulation?.running;

  const start = async () => {
    setMessage(null);
    try {
      await startSimulation(choice);
      onStarted();
    } catch (e) {
      setMessage(e.message);
    }
  };

  const stop = async () => {
    try {
      await stopSimulation();
    } catch (e) {
      setMessage(e.message);
    }
  };

  return (
    <div className="simcontrol">
      {running ? (
        <>
          <span className="sim-progress">
            SIM <b>{simulation.scenario}</b> · {simulation.phase} · {simulation.cycle}/
            {simulation.total_cycles}
          </span>
          <button className="btn btn-danger" onClick={stop}>Stop</button>
        </>
      ) : (
        <>
          <select value={choice} onChange={(e) => setChoice(e.target.value)} title="Scenario">
            {scenarios.map((s) => (
              <option key={s.name} value={s.name}>
                {s.name} ({s.duration_s}s)
              </option>
            ))}
          </select>
          <button className="btn" onClick={start} disabled={!scenarios.length}>
            Run simulation
          </button>
        </>
      )}
      {message && <span className="sim-error">{message}</span>}
    </div>
  );
}
