"""Build `ping` commands and parse their output on Windows and Linux.

We call the system ping instead of raw ICMP sockets because raw sockets need
admin/root rights. Parsing is locale-tolerant: a reply line is any line that
contains "TTL=" (same in every Windows language), and the time is the number
right before "ms".
"""

import re

# "time=12ms", "time<1ms", "time=12.3 ms", "Zeit=12ms" (German Windows)
_TIME_RE = re.compile(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", re.IGNORECASE)


def build_ping_command(host, count, timeout_ms, os_name):
    """Return the argument list for one ping run."""
    if os_name == "windows":
        # -n count, -w per-reply timeout in ms
        return ["ping", "-n", str(count), "-w", str(timeout_ms), host]
    # Linux: -c count, -W per-reply timeout in whole seconds, -i 0.2 s spacing (no root needed)
    timeout_s = max(1, round(timeout_ms / 1000))
    return ["ping", "-n", "-c", str(count), "-W", str(timeout_s), "-i", "0.2", host]


def parse_ping_output(output, sent):
    """Return dict(replies, rtts_ms, avg_rtt_ms, loss_pct) from raw ping text.

    Windows prints "Reply from X: Destination host unreachable." without TTL,
    so those lines are correctly NOT counted as replies.
    A reported "<1ms" is stored as 1.0 ms (its upper bound).
    """
    rtts = []
    for line in output.splitlines():
        if "ttl=" not in line.lower():
            continue
        match = _TIME_RE.search(line)
        if match:
            rtts.append(float(match.group(1).replace(",", ".")))

    replies = len(rtts)
    loss_pct = round(100.0 * (sent - replies) / sent, 1) if sent else 100.0
    avg = round(sum(rtts) / replies, 2) if replies else None
    return {"replies": replies, "rtts_ms": rtts, "avg_rtt_ms": avg, "loss_pct": max(0.0, loss_pct)}
