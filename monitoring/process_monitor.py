"""Process monitoring.

Lists running processes with CPU, memory, thread count and status.
Protected system processes (System, Idle, many services) raise AccessDenied
for some fields; those fields are left blank instead of crashing.
"""
from datetime import datetime

import psutil
import pandas as pd

import config
from utils.logger import get_logger

log = get_logger("process")

_ATTRS = ["pid", "name", "username", "status", "cpu_percent", "memory_info",
          "memory_percent", "num_threads", "create_time"]

COLUMNS = ["pid", "name", "user", "status", "cpu_percent", "memory_mb",
           "memory_percent", "threads", "started"]


class ProcessMonitor:
    """psutil caches Process objects across process_iter() calls, so the
    second call gives real cpu_percent values (the first is always 0.0)."""

    def __init__(self):
        self._cpu_count = psutil.cpu_count(logical=True) or 1
        self.snapshot()   # prime per-process CPU counters

    def snapshot(self) -> pd.DataFrame:
        rows = []
        for proc in psutil.process_iter(_ATTRS, ad_value=None):
            try:
                info = proc.info
                if info["pid"] == 0:   # "System Idle Process" reports idle time, not load
                    continue
                mem = info["memory_info"]
                rows.append({
                    "pid": info["pid"],
                    "name": info["name"] or "?",
                    # Windows usernames look like DOMAIN\\user; keep only the user part
                    "user": (info["username"] or "").split("\\")[-1],
                    "status": info["status"] or "unknown",
                    # On Windows a process can show over 100% (one core = 100%); scale to the whole machine.
                    "cpu_percent": round((info["cpu_percent"] or 0.0) / self._cpu_count, 1),
                    "memory_mb": round(mem.rss / 1024**2, 1) if mem else 0.0,
                    "memory_percent": round(info["memory_percent"] or 0.0, 2),
                    "threads": info["num_threads"] or 0,
                    # fromtimestamp() converts the epoch value to local time
                    "started": datetime.fromtimestamp(info["create_time"]) if info["create_time"] else None,
                })
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue   # process exited while we were reading it
            except psutil.AccessDenied:
                continue
        df = pd.DataFrame(rows, columns=COLUMNS)
        df["started"] = pd.to_datetime(df["started"])
        return df.sort_values("cpu_percent", ascending=False, ignore_index=True)


def top_processes(df: pd.DataFrame, by: str = "cpu_percent",
                  n: int = config.TOP_PROCESS_COUNT) -> pd.DataFrame:
    return df.nlargest(n, by) if not df.empty else df


def status_summary(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"total": 0, "threads": 0, "by_status": {}}
    return {
        "total": len(df),
        "threads": int(df["threads"].sum()),
        "by_status": df["status"].value_counts().to_dict(),
    }


def kill_process(pid: int) -> tuple[bool, str]:
    """Terminate a process. Returns (success, message)."""
    if config.PUBLIC_MODE:
        log.warning("Blocked terminate request for pid %s (public mode)", pid)
        return False, "Terminating processes is disabled on the public demo"
    try:
        proc = psutil.Process(pid)
        name = proc.name()
        proc.terminate()
        proc.wait(timeout=3)
        log.warning("Process terminated by user: %s (pid %s)", name, pid)
        return True, f"Terminated {name} (PID {pid})"
    except psutil.NoSuchProcess:
        return False, f"PID {pid} no longer exists"
    except psutil.AccessDenied:
        log.error("Access denied terminating pid %s", pid)
        return False, f"Access denied for PID {pid} (requires administrator rights)"
    except psutil.TimeoutExpired:
        return False, f"PID {pid} did not exit within 3 seconds"
