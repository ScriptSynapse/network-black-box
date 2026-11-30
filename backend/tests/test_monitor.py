"""Phase 2 tests: parsers (on saved real-format samples) and the engine (with fake probes)."""

from blackbox.models import Measurement
from blackbox.monitor import probes as real_probes
from blackbox.monitor.engine import MonitorEngine
from blackbox.monitor.netinfo import parse_linux_routes, parse_netsh_wlan, parse_windows_routes
from blackbox.monitor.ping_parser import build_ping_command, parse_ping_output

WIN_OK = """
Pinging 1.1.1.1 with 32 bytes of data:
Reply from 1.1.1.1: bytes=32 time=14ms TTL=57
Reply from 1.1.1.1: bytes=32 time=12ms TTL=57
Request timed out.
Reply from 1.1.1.1: bytes=32 time=16ms TTL=57

Ping statistics for 1.1.1.1:
    Packets: Sent = 4, Received = 3, Lost = 1 (25% loss),
"""
WIN_SUB_MS = "Reply from 192.168.1.1: bytes=32 time<1ms TTL=64\n"
WIN_UNREACHABLE = """
Reply from 192.168.1.5: Destination host unreachable.
Reply from 192.168.1.5: Destination host unreachable.
    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),
"""
LINUX_OK = """PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.
64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=12.3 ms
64 bytes from 1.1.1.1: icmp_seq=2 ttl=57 time=13.7 ms
"""
WIN_ROUTES = """
IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.168.1.1    192.168.1.5     35
          0.0.0.0          0.0.0.0     192.168.56.1   192.168.56.10    281
===========================================================================
Persistent Routes:
  Network Address          Netmask  Gateway Address  Metric
          0.0.0.0          0.0.0.0      192.168.1.1  Default
"""
LINUX_ROUTES = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask
wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000
eth0\t00000000\t0100000A\t0003\t0\t0\t100\t00000000
"""
NETSH = """
    Name                   : Wi-Fi
    State                  : connected
    SSID                   : HostelNet
    BSSID                  : aa:bb:cc:dd:ee:ff
    Signal                 : 82%
"""


# ---------- parsers ----------
def test_windows_ping_with_one_loss():
    r = parse_ping_output(WIN_OK, sent=4)
    assert r["replies"] == 3 and r["loss_pct"] == 25.0 and r["avg_rtt_ms"] == 14.0


def test_windows_sub_millisecond_reply():
    assert parse_ping_output(WIN_SUB_MS, sent=1)["rtts_ms"] == [1.0]


def test_destination_unreachable_is_not_a_reply():
    r = parse_ping_output(WIN_UNREACHABLE, sent=2)
    assert r["replies"] == 0 and r["loss_pct"] == 100.0 and r["avg_rtt_ms"] is None


def test_linux_ping():
    r = parse_ping_output(LINUX_OK, sent=2)
    assert r["rtts_ms"] == [12.3, 13.7] and r["loss_pct"] == 0.0


def test_ping_commands_per_os():
    assert build_ping_command("h", 4, 2000, "windows") == ["ping", "-n", "4", "-w", "2000", "h"]
    assert build_ping_command("h", 1, 1000, "linux")[:5] == ["ping", "-n", "-c", "1", "-W"]


def test_windows_route_picks_lowest_metric():
    assert parse_windows_routes(WIN_ROUTES) == ("192.168.1.1", "192.168.1.5")


def test_linux_route_picks_lowest_metric():
    assert parse_linux_routes(LINUX_ROUTES) == ("10.0.0.1", "eth0")


def test_no_route():
    assert parse_windows_routes("") is None and parse_linux_routes("") is None


def test_netsh_wlan_ignores_bssid():
    assert parse_netsh_wlan(NETSH) == {"ssid": "HostelNet", "signal_pct": 82}


# ---------- engine with fake probes ----------
CFG = {"interval_s": 5, "timeout_ms": 1000, "gateway": None, "external_host": "1.1.1.1",
       "external_tcp_port": 443, "ping_count": 4, "dns_domain": "example.com", "dns_server": None}


class FakeProbes:
    """Returns scripted interface states; every other probe succeeds."""
    skipped = staticmethod(real_probes.skipped)

    def __init__(self):
        self.iface = {"ok": True, "gateway": "192.168.1.1", "ssid": "Home"}

    def probe_interface(self, override=None):
        d = {"interface": "Wi-Fi", "ip": "192.168.1.5", "gateway": self.iface["gateway"],
             "ssid": self.iface["ssid"]}
        return Measurement(probe="interface", ok=self.iface["ok"], detail=d,
                           error=None if self.iface["ok"] else "interface is down")

    def probe_ping(self, name, host, count, timeout_ms):
        return Measurement(probe=name, ok=True, target=host, rtt_ms=5.0, loss_pct=0.0)

    def probe_tcp(self, host, port, timeout_s):
        return Measurement(probe="external_tcp", ok=True, target=f"{host}:{port}", rtt_ms=9.0)

    def probe_dns(self, domain, timeout_s, ns=None):
        return Measurement(probe="dns", ok=True, target=domain, rtt_ms=20.0)


def test_cycle_returns_all_five_probes():
    engine = MonitorEngine(CFG, FakeProbes())
    ms, events = engine.run_cycle()
    assert [m.probe for m in ms] == ["interface", "gateway", "external_icmp", "external_tcp", "dns"]
    assert all(m.ts and m.source == "real" for m in ms)
    assert events == []  # first cycle has nothing to compare with


def test_interface_down_skips_network_probes_and_logs_change():
    fake = FakeProbes()
    engine = MonitorEngine(CFG, fake)
    engine.run_cycle()
    fake.iface["ok"] = False
    ms, events = engine.run_cycle()
    assert all(m.status == "skipped" for m in ms[1:])
    assert events[0].type == "state_change" and "lost" in events[0].message


def test_ssid_change_is_an_event():
    fake = FakeProbes()
    engine = MonitorEngine(CFG, fake)
    engine.run_cycle()
    fake.iface["ssid"] = "Hotspot"
    _, events = engine.run_cycle()
    assert any(e.evidence.get("field") == "ssid" for e in events)


def test_long_gap_is_a_note_not_an_outage():
    engine = MonitorEngine(CFG, FakeProbes())
    engine.run_cycle()
    engine._last_cycle_wall -= 120  # pretend the laptop slept for 2 minutes
    _, events = engine.run_cycle()
    assert [e.type for e in events] == ["note"]


def test_sink_receives_records_and_bad_sink_is_contained():
    engine = MonitorEngine(CFG, FakeProbes())
    got = []
    engine.add_sink(lambda ms, ev: 1 / 0)  # broken sink
    engine.add_sink(lambda ms, ev: got.append(len(ms)))
    engine.run_cycle()
    assert got == [5]
