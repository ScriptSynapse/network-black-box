"""Find the default gateway, the active interface and (on Windows) Wi-Fi details.

psutil has no default-gateway API, so we read it from the OS:
  Windows: `route print -4 0.0.0.0`
  Linux:   /proc/net/route
Every function returns None / {} instead of raising when something is unavailable.
"""

import logging
import platform
import re
import socket
import struct
import subprocess

import psutil

log = logging.getLogger("blackbox.monitor.netinfo")

OS_NAME = "windows" if platform.system() == "Windows" else "linux"
# Stop a console window flashing up for each subprocess on Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_ROUTE_RE = re.compile(
    r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s*$",
    re.MULTILINE,
)


def run_command(args, timeout_s):
    """Run a command and return its stdout as text, or None on failure/timeout."""
    try:
        result = subprocess.run(
            args, capture_output=True, timeout=timeout_s, creationflags=NO_WINDOW,
            text=True, encoding="utf-8", errors="replace",
        )
        return result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
        log.debug("Command failed", extra={"data": {"cmd": args[0], "error": str(exc)}})
        return None


def parse_windows_routes(text):
    """Return (gateway, interface_ip) with the lowest metric, or None."""
    routes = [(int(m), gw, ip) for gw, ip, m in _ROUTE_RE.findall(text or "")]
    if not routes:
        return None
    _, gateway, iface_ip = min(routes)
    return gateway, iface_ip


def parse_linux_routes(text):
    """Return (gateway, interface_name) with the lowest metric from /proc/net/route, or None."""
    best = None
    for line in (text or "").splitlines()[1:]:
        cols = line.split()
        if len(cols) < 7 or cols[1] != "00000000":
            continue
        flags, metric = int(cols[3], 16), int(cols[6])
        if not flags & 0x2:  # RTF_GATEWAY
            continue
        gateway = socket.inet_ntoa(struct.pack("<L", int(cols[2], 16)))
        if best is None or metric < best[0]:
            best = (metric, gateway, cols[0])
    return (best[1], best[2]) if best else None


def _iface_for_ip(ip):
    for name, addrs in psutil.net_if_addrs().items():
        if any(a.family == socket.AF_INET and a.address == ip for a in addrs):
            return name
    return None


def _ipv4_of(iface):
    for a in psutil.net_if_addrs().get(iface, []):
        if a.family == socket.AF_INET:
            return a.address
    return None


def get_default_route():
    """Return {gateway, interface, ip} for the active default route, or None."""
    if OS_NAME == "windows":
        parsed = parse_windows_routes(run_command(["route", "print", "-4", "0.0.0.0"], 3))
        if not parsed:
            return None
        gateway, ip = parsed
        return {"gateway": gateway, "interface": _iface_for_ip(ip), "ip": ip}

    try:
        with open("/proc/net/route", encoding="utf-8") as f:
            parsed = parse_linux_routes(f.read())
    except OSError:
        return None
    if not parsed:
        return None
    gateway, iface = parsed
    return {"gateway": gateway, "interface": iface, "ip": _ipv4_of(iface)}


def interface_is_up(iface):
    stats = psutil.net_if_stats().get(iface) if iface else None
    return bool(stats and stats.isup)


def parse_netsh_wlan(text):
    """Return {ssid, signal_pct} from `netsh wlan show interfaces`, or {}."""
    info = {}
    ssid = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", text or "", re.MULTILINE)
    signal = re.search(r"^\s*Signal\s*:\s*(\d+)\s*%", text or "", re.MULTILINE)
    if ssid:
        info["ssid"] = ssid.group(1)
    if signal:
        info["signal_pct"] = int(signal.group(1))
    return info


def get_wifi_info():
    """Wi-Fi SSID and signal strength. Windows only; {} elsewhere or when not on Wi-Fi."""
    if OS_NAME != "windows":
        return {}
    return parse_netsh_wlan(run_command(["netsh", "wlan", "show", "interfaces"], 3))
