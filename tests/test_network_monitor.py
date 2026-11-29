import os
import socket

from monitoring import network_monitor as nm


def listening_socket():
    """A real TCP server socket on a free port of 127.0.0.1."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))   # port 0 = let the OS pick a free port
    server.listen()
    return server


def test_exposure():
    assert nm.exposure("0.0.0.0") == "All interfaces"
    assert nm.exposure("::") == "All interfaces"
    assert nm.exposure("127.0.0.1") == "This computer only"
    assert nm.exposure("::1") == "This computer only"
    assert nm.exposure("192.168.1.20") == "One interface"


def test_listening_ports_finds_our_socket():
    with listening_socket() as server:
        port = server.getsockname()[1]
        rows = [r for r in nm.get_listening_ports() if r["port"] == port]
    assert rows, f"port {port} should be listed"
    assert rows[0]["pid"] == os.getpid()
    assert rows[0]["exposure"] == "This computer only"


def test_check_target_reachable():
    with listening_socket() as server:
        port = server.getsockname()[1]
        result = nm.check_target("local test", "127.0.0.1", port)
    assert result["reachable"] is True
    assert result["ip"] == "127.0.0.1"
    assert result["connect_ms"] >= 0 and result["error"] == ""


def test_check_target_closed_port():
    with listening_socket() as server:
        port = server.getsockname()[1]
    # The socket is closed now, so nothing listens on that port any more.
    # (Windows retries a refused localhost connect for ~2 s, hence the longer timeout.)
    result = nm.check_target("closed", "127.0.0.1", port, timeout=5)
    assert result["reachable"] is False
    assert result["connect_ms"] is None and result["error"]


def test_check_target_dns_failure():
    # ".invalid" is reserved (RFC 2606) and can never resolve.
    result = nm.check_target("bad name", "no-such-host.invalid", 443)
    assert result["reachable"] is False
    assert result["ip"] is None
    assert result["error"].startswith("DNS lookup failed")
