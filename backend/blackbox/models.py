"""Structured records shared by the monitor, recorder and (later) detector."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional

PROBES = ("interface", "gateway", "external_icmp", "external_tcp", "dns")
STATUSES = ("done", "skipped", "timeout", "error")
SOURCES = ("real", "simulated")
EVENT_TYPES = ("state_change", "warning", "failure", "recovery", "escalation", "note")


def utc_now_iso():
    """ISO-8601 UTC timestamp with milliseconds. Sorts correctly as text."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Measurement:
    probe: str                       # one of PROBES
    ok: bool                         # did the probe succeed?
    target: Optional[str] = None     # IP / host / domain probed
    status: str = "done"             # done | skipped | timeout | error
    rtt_ms: Optional[float] = None   # response time
    loss_pct: Optional[float] = None # packet loss (ICMP only)
    error: Optional[str] = None      # short reason when ok is False
    detail: dict = field(default_factory=dict)  # extra info, e.g. interface name, SSID
    source: str = "real"             # real | simulated
    ts: str = field(default_factory=utc_now_iso)

    def to_dict(self):
        return asdict(self)


@dataclass
class Event:
    type: str                        # one of EVENT_TYPES
    message: str
    probe: Optional[str] = None
    evidence: dict = field(default_factory=dict)
    origin: str = "measured"         # measured | inferred
    source: str = "real"
    ts: str = field(default_factory=utc_now_iso)

    def to_dict(self):
        return asdict(self)
