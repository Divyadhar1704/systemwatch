"""Network service checks.

- get_listening_ports(): which programs are waiting for incoming TCP
  connections, and whether other machines can reach them.
- check_target(): can THIS machine reach a remote service? Measures the DNS
  lookup and the TCP connect separately, like a simple uptime monitor.
"""
import ipaddress
import socket
import time

import psutil

import config
from utils.logger import get_logger

log = get_logger("network")


def exposure(ip: str) -> str:
    """Who can connect to a port listening on this local address."""
    if ip in ("0.0.0.0", "::"):
        return "All interfaces"         # reachable from the network (if the firewall allows)
    try:
        if ipaddress.ip_address(ip.split("%")[0]).is_loopback:
            return "This computer only"   # 127.0.0.1 / ::1
    except ValueError:
        return "Unknown"
    return "One interface"


def _process_name(pid, cache: dict) -> str:
    if not pid:
        return "-"
    if pid not in cache:
        try:
            cache[pid] = psutil.Process(pid).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            cache[pid] = "-"            # process exited or is protected: skip, don't fail
    return cache[pid]


def get_listening_ports() -> list[dict]:
    """TCP ports in the LISTEN state (a server waiting for connections)."""
    names: dict[int, str] = {}
    seen = set()
    rows = []
    for conn in psutil.net_connections(kind="tcp"):
        if conn.status != psutil.CONN_LISTEN or not conn.laddr:
            continue
        ip, port = conn.laddr.ip, conn.laddr.port
        if (ip, port, conn.pid) in seen:
            continue
        seen.add((ip, port, conn.pid))
        rows.append({
            "port": port,
            "address": ip,
            "exposure": exposure(ip),
            "service": config.WELL_KNOWN_PORTS.get(port, ""),
            "pid": conn.pid,
            "process": _process_name(conn.pid, names),
        })
    return sorted(rows, key=lambda r: (r["port"], r["address"]))


def _elapsed_ms(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 1)


def check_target(name: str, host: str, port: int,
                 timeout: float = config.REACHABILITY_TIMEOUT_SECONDS) -> dict:
    """Try to open a TCP connection to host:port.

    Two steps are timed separately because they fail for different reasons:
      1. DNS lookup  - turn the host name into an IP address
      2. TCP connect - the three-way handshake (SYN, SYN-ACK, ACK) with that IP
    Nothing is sent after connecting; the connection is closed straight away.
    IPv4 only, to keep the result easy to read.
    """
    result = {"name": name, "target": f"{host}:{port}", "ip": None, "reachable": False,
              "dns_ms": None, "connect_ms": None, "error": ""}

    start = time.monotonic()
    try:
        address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    except socket.gaierror as exc:
        result["error"] = f"DNS lookup failed ({exc.strerror})"
        return result
    result["dns_ms"] = _elapsed_ms(start)
    result["ip"] = address[0]

    start = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(address)
    except TimeoutError:
        result["error"] = f"No answer within {timeout:g} s (timeout)"
        return result
    except ConnectionRefusedError:
        result["error"] = "Connection refused (host is up, nothing listening on that port)"
        return result
    except OSError as exc:
        result["error"] = f"Connection failed ({exc.strerror or exc})"
        return result
    result["connect_ms"] = _elapsed_ms(start)
    result["reachable"] = True
    return result


def check_all(targets=config.REACHABILITY_TARGETS) -> list[dict]:
    """Check every configured target, one after another."""
    return [check_target(name, host, port) for name, host, port in targets]
