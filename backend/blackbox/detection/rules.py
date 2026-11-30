"""Threshold rules: which symptoms a cycle shows, and which layer that points to.

All thresholds come from the `detection` section of config.yaml.
"""

from statistics import mean, median

# Layer ranking: an open incident may only move UP this list (escalation).
LAYER_RANK = {
    ("degradation", "warning"): 1,
    ("degradation", "failure"): 2,
    ("dns", "failure"): 3,
    ("external", "failure"): 4,
    ("gateway", "failure"): 5,
    ("interface", "failure"): 6,
}

# Why each layer is the likely one. Shown as an INFERRED explanation.
LAYER_EXPLANATION = {
    "interface": "No active interface or default route, so nothing beyond the laptop "
                 "could be tested. Likely Wi-Fi disconnection or adapter problem.",
    "gateway": "The gateway (router / hotspot) stopped answering. Everything beyond it "
               "fails as a consequence, so the problem is most likely on the local link.",
    "external": "The gateway answered, but the external host failed on both ICMP and TCP. "
                "The local network works; the path to the internet (ISP / upstream) does not.",
    "dns": "The gateway and the external IP address were reachable, but DNS lookups "
           "failed. Connectivity exists; name resolution does not.",
    "degradation": "Everything stayed reachable, but latency or packet loss went above "
                   "the configured thresholds. The network worked, but poorly.",
}

# Symptom name -> (event type when it starts, probe, layer it suggests)
SYMPTOMS = {
    "interface_down": ("failure", "interface"),
    "gateway_down": ("failure", "gateway"),
    "external_down": ("failure", "external_icmp"),
    "dns_fail": ("failure", "dns"),
    "packet_loss": ("warning", "external_icmp"),
    "gateway_slow": ("warning", "gateway"),
    "external_slow": ("warning", "external_icmp"),
    "dns_slow": ("warning", "dns"),
}


def by_probe(measurements):
    return {m.probe: m for m in measurements}


def _failed(m):
    return m is not None and not m.ok and m.status != "skipped"


def _rtts(window, probe):
    return [c[probe].rtt_ms for c in window
            if probe in c and c[probe].ok and c[probe].rtt_ms is not None]


def find_symptoms(window, cfg):
    """window = list of recent cycles (dict probe -> Measurement), newest last.

    Hard failures use the newest cycle only; slowness uses the window median,
    so one jittery reading cannot raise a warning by itself.
    Returns {symptom: description dict}.
    """
    now = window[-1]
    found = {}
    iface, gw, icmp, tcp, dns = (now.get(p) for p in
                                 ("interface", "gateway", "external_icmp", "external_tcp", "dns"))

    if iface is not None and not iface.ok:
        found["interface_down"] = {"error": iface.error}
        return found  # every other probe was skipped

    if _failed(gw):
        found["gateway_down"] = {"target": gw.target, "error": gw.error}
    if _failed(icmp) and _failed(tcp):
        found["external_down"] = {"target": icmp.target, "error": tcp.error}
    if _failed(dns):
        found["dns_fail"] = {"target": dns.target, "error": dns.error}

    need = min(2, len(window))  # at least 2 readings before judging a median
    gw_rtts = _rtts(window, "gateway")
    if len(gw_rtts) >= need and median(gw_rtts) > cfg["gateway_rtt_warn_ms"]:
        found["gateway_slow"] = {"median_ms": round(median(gw_rtts), 1),
                                 "threshold_ms": cfg["gateway_rtt_warn_ms"]}
    ext_rtts = _rtts(window, "external_icmp")
    if len(ext_rtts) >= need and median(ext_rtts) > cfg["external_rtt_warn_ms"]:
        found["external_slow"] = {"median_ms": round(median(ext_rtts), 1),
                                  "threshold_ms": cfg["external_rtt_warn_ms"]}
    dns_rtts = _rtts(window, "dns")
    if len(dns_rtts) >= need and median(dns_rtts) > cfg["dns_slow_ms"]:
        found["dns_slow"] = {"median_ms": round(median(dns_rtts), 1),
                             "threshold_ms": cfg["dns_slow_ms"]}

    if "external_down" not in found:
        # Loss only from cycles where the host answered at all; a host that does not
        # answer is "external_down", not packet loss (and must not linger in the average).
        losses = [c["external_icmp"].loss_pct for c in window
                  if "external_icmp" in c and c["external_icmp"].ok
                  and c["external_icmp"].loss_pct is not None]
        if losses and mean(losses) > cfg["loss_warn_pct"]:
            found["packet_loss"] = {"mean_pct": round(mean(losses), 1),
                                    "threshold_pct": cfg["loss_warn_pct"]}
    return found


# While a probe is completely down, its latency/loss cannot be measured.
# Those symptoms are carried over unchanged instead of being reported as "recovered".
UNMEASURABLE_WHEN = {
    "gateway_down": ("gateway_slow",),
    "external_down": ("external_slow", "packet_loss"),
    "dns_fail": ("dns_slow",),
    "interface_down": tuple(SYMPTOMS),
}


def classify(symptoms, cfg):
    """Pick the likely layer from the active symptoms (top-down). None = healthy."""
    for name, layer in (("interface_down", "interface"), ("gateway_down", "gateway"),
                        ("external_down", "external"), ("dns_fail", "dns")):
        if name in symptoms:
            return layer, "failure"
    loss = symptoms.get("packet_loss")
    if loss and loss["mean_pct"] >= cfg["loss_fail_pct"]:
        return "degradation", "failure"
    if symptoms:
        return "degradation", "warning"
    return None


def measurement_anomaly(m, cfg):
    """Is this single measurement abnormal? Used to find the EARLIEST anomaly.

    Returns a short description, or None. Stricter than incident detection
    on purpose: it looks at single readings, not medians.
    """
    if m["status"] == "skipped":
        return None
    probe = m["probe"]
    if not m["ok"]:
        return f"{probe} failed ({m.get('error') or 'no reply'})"
    rtt, loss = m.get("rtt_ms"), m.get("loss_pct")
    if probe == "gateway" and rtt is not None and rtt > cfg["gateway_rtt_warn_ms"]:
        return f"gateway latency {rtt:.0f} ms"
    if probe == "external_icmp":
        if loss is not None and loss > cfg["loss_warn_pct"]:
            return f"packet loss {loss:.0f}%"
        if rtt is not None and rtt > cfg["external_rtt_warn_ms"]:
            return f"internet latency {rtt:.0f} ms"
    if probe == "dns" and rtt is not None and rtt > cfg["dns_slow_ms"]:
        return f"DNS response {rtt:.0f} ms"
    return None
