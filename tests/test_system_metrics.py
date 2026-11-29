import subprocess
import sys
import threading
import time
from collections import namedtuple
from datetime import timedelta

import config
from monitoring import system_metrics as sm
from monitoring.process_monitor import ProcessMonitor, kill_process, status_summary, top_processes

CpuTimes = namedtuple("CpuTimes", "user system idle")


def test_cpu_percent_formula():
    t0 = CpuTimes(user=100, system=50, idle=850)
    t1 = CpuTimes(user=130, system=70, idle=900)   # busy +50, total +100
    assert sm.cpu_percent_between(t0, t1) == 50.0


def test_cpu_percent_no_elapsed_time():
    t = CpuTimes(1, 1, 1)
    assert sm.cpu_percent_between(t, t) == 0.0


def test_snapshot_values_are_in_valid_ranges():
    c = sm.MetricsCollector()
    time.sleep(0.3)
    s = c.collect()
    assert 0 <= s["cpu"]["percent"] <= 100
    assert len(s["cpu"]["per_core"]) >= 1
    assert 0 < s["memory"]["percent"] <= 100
    assert s["memory"]["available"] <= s["memory"]["total"]
    assert s["disks"], "at least one disk partition expected"
    assert all(0 <= d["percent"] <= 100 for d in s["disks"])
    assert s["network"]["sent_rate"] >= 0 and s["network"]["recv_rate"] >= 0
    assert s["uptime"].total_seconds() > 0
    assert len(c.history) == 1


def test_cpu_is_measured_across_threads():
    """Regression: psutil.cpu_percent() returned 0.0 on each new Streamlit thread."""
    c = sm.MetricsCollector()
    results = []

    def burn_and_collect():
        end = time.time() + 0.5
        while time.time() < end:
            pass
        results.append(c.collect()["cpu"]["percent"])

    for _ in range(2):
        t = threading.Thread(target=burn_and_collect)
        t.start()
        t.join()
    assert all(r > 0 for r in results), results


def test_history_is_bounded():
    c = sm.MetricsCollector(history_size=3)
    for _ in range(5):
        c.collect()
    assert len(c.history) == 3
    assert list(c.history_frame().columns)[:3] == ["timestamp", "cpu_percent", "ram_percent"]


def test_helpers():
    assert sm.bytes_to_human(1536) == "1.5 KB"
    assert sm.format_uptime(timedelta(days=2, hours=3, minutes=4)) == "2d 3h 4m"
    assert sm.format_uptime(timedelta(minutes=5)) == "0h 5m"


def test_process_snapshot():
    pm = ProcessMonitor()
    df = pm.snapshot()
    assert len(df) > 10
    assert {"pid", "name", "cpu_percent", "memory_mb"} <= set(df.columns)
    assert df["cpu_percent"].between(0, 100).all()
    assert len(top_processes(df, "memory_mb", 5)) == 5
    assert status_summary(df)["total"] == len(df)


def test_public_mode_blocks_terminate(monkeypatch):
    """On the public demo nobody may kill processes on the host."""
    monkeypatch.setattr(config, "PUBLIC_MODE", True)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ok, msg = kill_process(child.pid)
        assert not ok
        assert "disabled" in msg
        assert child.poll() is None, "the child process must still be running"
    finally:
        child.kill()
        child.wait()
