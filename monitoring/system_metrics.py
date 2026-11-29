"""Real-time system metrics using psutil.

`MetricsCollector.collect()` returns one snapshot of CPU, memory, disk and
network state, and appends a flat row to an in-memory history used for
charts and CSV export.
"""
import platform
import socket
import time
from collections import deque
from datetime import datetime, timedelta

import psutil

import config
from utils.logger import get_logger

log = get_logger("metrics")


def get_system_info() -> dict:
    """Static host information (does not change while running)."""
    boot = datetime.fromtimestamp(psutil.boot_time())
    freq = None
    try:
        f = psutil.cpu_freq()
        freq = round(f.max or f.current, 0) if f else None
    except (NotImplementedError, OSError):
        pass
    return {
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "os_version": platform.version(),
        "architecture": platform.machine(),
        "processor": platform.processor() or "Unknown",
        "physical_cores": psutil.cpu_count(logical=False) or 0,
        "logical_cores": psutil.cpu_count(logical=True) or 0,
        "cpu_max_mhz": freq,
        "boot_time": boot,
        "python": platform.python_version(),
    }


def get_uptime() -> timedelta:
    return datetime.now() - datetime.fromtimestamp(psutil.boot_time())


def format_uptime(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    return f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"


def bytes_to_human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def cpu_percent_between(t0, t1) -> float:
    """CPU busy % between two psutil.cpu_times() samples.

    busy = total - idle. We compute this ourselves instead of calling
    psutil.cpu_percent(interval=None), because psutil keeps that state per
    thread and Streamlit runs each rerun on a new thread (it would return 0.0).
    """
    def idle(t):
        return t.idle + getattr(t, "iowait", 0.0)   # iowait exists on Linux only
    total = sum(t1) - sum(t0)
    if total <= 0:
        return 0.0
    busy = total - (idle(t1) - idle(t0))
    return round(min(max(100.0 * busy / total, 0.0), 100.0), 1)


def get_memory() -> dict:
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()   # the Windows page file
    return {
        "percent": vm.percent,
        "total": vm.total,
        "used": vm.used,
        "available": vm.available,
        "swap_percent": sm.percent,
        "swap_total": sm.total,
        "swap_used": sm.used,
    }


def get_disks() -> list[dict]:
    """Usage for each mounted partition. Skips drives without media
    (for example an empty card reader), which raise errors on Windows."""
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError) as exc:
            log.warning("Cannot read disk %s: %s", part.mountpoint, exc)
            continue
        disks.append({
            "device": part.device,
            "mountpoint": part.mountpoint,
            "fstype": part.fstype,
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": usage.percent,
        })
    return disks


def get_network_interfaces() -> list[dict]:
    """Interface name, IPv4 address, link state and speed."""
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    result = []
    for name, addr_list in addrs.items():
        ipv4 = next((a.address for a in addr_list if a.family == socket.AF_INET), "-")
        mac = next((a.address for a in addr_list if a.family == psutil.AF_LINK), "-")
        st = stats.get(name)
        result.append({
            "interface": name,
            "ipv4": ipv4,
            "mac": mac,
            "is_up": bool(st.isup) if st else False,
            "speed_mbps": st.speed if st else 0,
            "mtu": st.mtu if st else 0,
        })
    return sorted(result, key=lambda r: (not r["is_up"], r["interface"]))


def get_connection_summary() -> dict:
    """Count TCP connections by state (ESTABLISHED, LISTEN, ...)."""
    counts: dict[str, int] = {}
    try:
        for conn in psutil.net_connections(kind="tcp"):
            counts[conn.status] = counts.get(conn.status, 0) + 1
    except (psutil.AccessDenied, PermissionError, OSError) as exc:
        log.warning("Connection list unavailable: %s", exc)
        return {"error": "Access denied (run as administrator for full data)"}
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


class MetricsCollector:
    """Collects snapshots and keeps a rolling history.

    CPU times, network and disk I/O counters from psutil are cumulative since
    boot. Percentages and rates are computed from the difference between two
    consecutive samples, so the collector stores the previous counters.
    """

    def __init__(self, history_size: int = config.HISTORY_SIZE):
        self.history: deque[dict] = deque(maxlen=history_size)
        self._prev_net = psutil.net_io_counters()
        self._prev_disk_io = self._safe_disk_io()
        self._prev_time = time.monotonic()
        self._prev_cpu = psutil.cpu_times()
        self._prev_cores = psutil.cpu_times(percpu=True)

    @staticmethod
    def _safe_disk_io():
        try:
            return psutil.disk_io_counters()   # can be None if disk counters are disabled
        except (RuntimeError, OSError):
            return None

    def collect(self) -> dict:
        now = time.monotonic()
        elapsed = max(now - self._prev_time, 1e-6)

        cpu_now = psutil.cpu_times()
        cores_now = psutil.cpu_times(percpu=True)
        cpu = {
            "percent": cpu_percent_between(self._prev_cpu, cpu_now),
            "per_core": [cpu_percent_between(a, b) for a, b in zip(self._prev_cores, cores_now)],
        }
        self._prev_cpu, self._prev_cores = cpu_now, cores_now
        mem = get_memory()
        disks = get_disks()

        net = psutil.net_io_counters()
        sent_rate = (net.bytes_sent - self._prev_net.bytes_sent) / elapsed
        recv_rate = (net.bytes_recv - self._prev_net.bytes_recv) / elapsed

        disk_io = self._safe_disk_io()
        read_rate = write_rate = 0.0
        if disk_io and self._prev_disk_io:
            read_rate = (disk_io.read_bytes - self._prev_disk_io.read_bytes) / elapsed
            write_rate = (disk_io.write_bytes - self._prev_disk_io.write_bytes) / elapsed

        self._prev_net, self._prev_disk_io, self._prev_time = net, disk_io, now

        # Disk alerts use the fullest partition.
        max_disk = max(disks, key=lambda d: d["percent"]) if disks else None

        snapshot = {
            "timestamp": datetime.now(),
            "cpu": cpu,
            "memory": mem,
            "disks": disks,
            "network": {
                "bytes_sent": net.bytes_sent,
                "bytes_recv": net.bytes_recv,
                "packets_sent": net.packets_sent,
                "packets_recv": net.packets_recv,
                "errin": net.errin,
                "errout": net.errout,
                "dropin": net.dropin,
                "dropout": net.dropout,
                "sent_rate": max(sent_rate, 0.0),   # counters may reset when an adapter reconnects
                "recv_rate": max(recv_rate, 0.0),
            },
            "disk_io": {"read_rate": max(read_rate, 0.0), "write_rate": max(write_rate, 0.0)},
            "max_disk": max_disk,
            "uptime": get_uptime(),
        }

        self.history.append({
            "timestamp": snapshot["timestamp"],
            "cpu_percent": cpu["percent"],
            "ram_percent": mem["percent"],
            "ram_used_gb": round(mem["used"] / 1024**3, 3),
            "ram_available_gb": round(mem["available"] / 1024**3, 3),
            "swap_percent": mem["swap_percent"],
            "disk_max_percent": max_disk["percent"] if max_disk else 0.0,
            "net_sent_kbps": round(snapshot["network"]["sent_rate"] / 1024, 2),
            "net_recv_kbps": round(snapshot["network"]["recv_rate"] / 1024, 2),
            "disk_read_kbps": round(read_rate / 1024, 2),
            "disk_write_kbps": round(write_rate / 1024, 2),
        })
        return snapshot

    def history_frame(self):
        import pandas as pd
        return pd.DataFrame(list(self.history))
