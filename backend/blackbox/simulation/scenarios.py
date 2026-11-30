"""Scripted fault scenarios. Pure data: nothing here touches the real network.

Each phase lasts `seconds` and describes the network during that time.
A value given as (start, end) ramps linearly across the phase.
  gw / ext / tcp / dns : response time in ms, or DOWN
  loss                 : packet loss % to the external host
  iface                : False = interface disconnected
"""

DOWN = None

NORMAL = {"gw": (4, 6), "ext": (30, 36), "tcp": (40, 48), "loss": (0, 0), "dns": (8, 10)}


def phase(name, seconds, **changes):
    return {"name": name, "seconds": seconds, **NORMAL, "iface": True, **changes}


SCENARIOS = {
    "demo_outage": {
        "title": "Gradual failure with a 20-second outage (competition demo)",
        "phases": [
            phase("normal", 15),
            phase("latency_rising", 15, gw=(60, 240), ext=(90, 320), tcp=(100, 340), dns=(20, 60)),
            phase("packet_loss", 15, gw=(220, 280), ext=(300, 380), tcp=(320, 400),
                  loss=(30, 60), dns=(80, 120)),
            phase("dns_failing", 10, gw=(260, 300), ext=(380, 420), tcp=(400, 440),
                  loss=(60, 75), dns=DOWN),
            phase("full_outage", 20, gw=DOWN, ext=DOWN, tcp=DOWN, loss=(100, 100), dns=DOWN),
            phase("recovery", 30),
        ],
    },
    "gateway_failure": {
        "title": "Router / hotspot stops responding",
        "phases": [phase("normal", 15),
                   phase("gateway_down", 25, gw=DOWN, ext=DOWN, tcp=DOWN, loss=(100, 100), dns=DOWN),
                   phase("recovery", 30)],
    },
    "dns_failure": {
        "title": "DNS fails while IP connectivity works",
        "phases": [phase("normal", 15), phase("dns_down", 25, dns=DOWN), phase("recovery", 30)],
    },
    "isp_outage": {
        "title": "Gateway fine, internet unreachable",
        "phases": [phase("normal", 15),
                   phase("upstream_down", 25, ext=DOWN, tcp=DOWN, loss=(100, 100), dns=DOWN),
                   phase("recovery", 30)],
    },
    "latency_spike": {
        "title": "Sustained high latency, no loss",
        "phases": [phase("normal", 15),
                   phase("congested", 30, gw=(120, 180), ext=(250, 350), tcp=(260, 360),
                         dns=(40, 80)),
                   phase("recovery", 30)],
    },
    "packet_loss": {
        "title": "Heavy packet loss",
        "phases": [phase("normal", 15),
                   phase("lossy", 30, ext=(60, 90), loss=(20, 30)),
                   phase("recovery", 30)],
    },
    "normal_jitter": {
        "title": "10 minutes of normal hotspot-like jitter (false-alarm check)",
        "phases": [phase("normal", 600, gw=(3, 40), ext=(25, 60), tcp=(35, 90),
                         loss=(0, 5), dns=(6, 40), jitter=0.6)],
    },
    "wifi_drop": {
        "title": "Wi-Fi disconnects and reconnects",
        "phases": [phase("normal", 15), phase("disconnected", 20, iface=False),
                   phase("recovery", 30)],
    },
}
