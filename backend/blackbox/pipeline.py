"""Connects one data stream (real OR simulated) to the detector and the recorder.

    measurements -> Detector.process() -> Decision -> Recorder (incident + rows)

The real monitor and each simulation run get their own Pipeline and Detector,
so simulated cycles can never open, escalate or close a real incident.
"""

import logging

from blackbox.detection.detector import Detector

log = logging.getLogger("blackbox.pipeline")


class Pipeline:
    def __init__(self, recorder, detection_cfg, db_path, source="real", scenario=None):
        self.recorder = recorder
        self.detector = Detector(detection_cfg, source=source)
        self.detection_cfg = detection_cfg
        self.db_path = db_path
        self.source = source
        self.scenario = scenario
        self.incident_id = None
        self.incident_ids = []  # every incident this pipeline opened
        self.last_decision = None

    def on_cycle(self, measurements, events):
        """Engine/simulator sink: detect, then store everything in the right order."""
        d = self.detector.process(measurements)
        self.last_decision = d

        # 1. Open first, so this cycle's rows are already linked to the incident.
        if d.open:
            self.incident_id = self.recorder.create_incident(
                d.open["started_at"], d.open["likely_layer"], d.open["severity"],
                source=self.source, scenario=self.scenario)
            self.incident_ids.append(self.incident_id)
        if d.escalate and self.incident_id:
            self.recorder.update_incident(self.incident_id, **d.escalate)
        # 2. Close before recording, so the recovery event is inside the recovery window.
        if d.close and self.incident_id:
            self.recorder.close_incident(self.incident_id, d.close["ended_at"], self.source)

        self.recorder.record_cycle(measurements, list(events) + d.events)

        # 3. After closing, store the reconstructed summary for the incident list.
        if d.close and self.incident_id:
            self._store_summary(self.incident_id)
            self.incident_id = None
        return d

    def _store_summary(self, incident_id):
        from blackbox.reconstruction.timeline import build_timeline
        try:
            tl = build_timeline(self.db_path, incident_id, self.detection_cfg)
            anomaly = tl["earliest_anomaly"]
            self.recorder.update_incident(
                incident_id, summary=tl["summary"],
                first_anomaly_at=anomaly["ts"] if anomaly else None)
        except Exception:  # a summary failure must never stop recording
            log.exception("Could not build incident summary")
