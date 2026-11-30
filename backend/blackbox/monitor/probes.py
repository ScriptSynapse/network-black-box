"""Individual network probes. Each returns one Measurement and never raises."""

import socket
import time

from blackbox.models import Measurement
from blackbox.monitor import netinfo
from blackbox.monitor.ping_parser import build_ping_command, parse_ping_output

try:
    import dns.exception
    import dns.resolver
    HAVE_DNSPYTHON = True
except ImportError:  # handled gracefully: the DNS probe reports an error
    HAVE_DNSPYTHON = False


def probe_interface(gateway_override=None):
    """Active interface, IP, gateway and Wi-Fi details."""
    route = netinfo.get_default_route()
    if route is None:
        return Measurement(probe="interface", ok=False, error="no default route (disconnected?)")

    iface = route["interface"]
    up = netinfo.interface_is_up(iface)
    detail = {
        "interface": iface,
        "ip": route["ip"],
        "gateway": gateway_override or route["gateway"],
        "is_up": up,
        **netinfo.get_wifi_info(),
    }
    return Measurement(
        probe="interface", ok=up and bool(route["ip"]), target=iface,
        error=None if up else "interface is down", detail=detail,
    )


def probe_ping(probe_name, host, count, timeout_ms):
    """ICMP ping via the system ping command."""
    cmd = build_ping_command(host, count, timeout_ms, netinfo.OS_NAME)
    # Enough time for every packet to time out, plus 2 s of slack.
    output = netinfo.run_command(cmd, timeout_s=count * timeout_ms / 1000 + 2)
    if output is None:
        return Measurement(probe=probe_name, ok=False, target=host, status="error",
                           loss_pct=100.0, error="ping command failed or timed out")

    result = parse_ping_output(output, sent=count)
    ok = result["replies"] > 0
    return Measurement(
        probe=probe_name, ok=ok, target=host,
        status="done" if ok else "timeout",
        rtt_ms=result["avg_rtt_ms"], loss_pct=result["loss_pct"],
        error=None if ok else "no reply",
        detail={"sent": count, "replies": result["replies"], "rtts_ms": result["rtts_ms"]},
    )


def probe_tcp(host, port, timeout_s):
    """TCP connect time. Works even where ICMP is blocked."""
    target = f"{host}:{port}"
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            rtt = (time.perf_counter() - start) * 1000
        return Measurement(probe="external_tcp", ok=True, target=target, rtt_ms=round(rtt, 2))
    except socket.timeout:
        return Measurement(probe="external_tcp", ok=False, target=target, status="timeout",
                           error="connect timed out")
    except OSError as exc:
        return Measurement(probe="external_tcp", ok=False, target=target,
                           error=f"connect failed: {exc.strerror or exc}")


def probe_dns(domain, timeout_s, nameserver=None):
    """Resolve `domain` with dnspython, bypassing the OS DNS cache."""
    if not HAVE_DNSPYTHON:
        return Measurement(probe="dns", ok=False, target=domain, status="error",
                           error="dnspython not installed")
    try:
        resolver = dns.resolver.Resolver(configure=True)
    except dns.exception.DNSException as exc:
        return Measurement(probe="dns", ok=False, target=domain, status="error",
                           error=f"no DNS configuration: {exc.__class__.__name__}")
    if nameserver:
        resolver.nameservers = [nameserver]
    resolver.lifetime = timeout_s
    resolver.cache = None

    server = resolver.nameservers[0] if resolver.nameservers else None
    start = time.perf_counter()
    try:
        answer = resolver.resolve(domain, "A")
        rtt = (time.perf_counter() - start) * 1000
        return Measurement(probe="dns", ok=True, target=domain, rtt_ms=round(rtt, 2),
                           detail={"server": server, "answers": [r.to_text() for r in answer][:3]})
    except dns.exception.Timeout:
        return Measurement(probe="dns", ok=False, target=domain, status="timeout",
                           error="DNS timeout", detail={"server": server})
    except dns.resolver.NXDOMAIN:
        return Measurement(probe="dns", ok=False, target=domain, error="NXDOMAIN",
                           detail={"server": server})
    except dns.resolver.NoNameservers:
        return Measurement(probe="dns", ok=False, target=domain, error="no nameserver answered",
                           detail={"server": server})
    except dns.exception.DNSException as exc:
        return Measurement(probe="dns", ok=False, target=domain, status="error",
                           error=exc.__class__.__name__, detail={"server": server})


def skipped(probe_name, target, reason):
    return Measurement(probe=probe_name, ok=False, target=target, status="skipped", error=reason)
