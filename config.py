"""Central configuration for SystemWatch.

Every tunable value lives here so behaviour can be changed without
touching module code.
"""
import os
from pathlib import Path

# ---------------------------------------------------------- deployment
# Set the environment variable SYSTEMWATCH_PUBLIC=1 on a public server.
# Public mode disables process termination, because anyone with the link
# could otherwise kill processes on the host.
PUBLIC_MODE = os.environ.get("SYSTEMWATCH_PUBLIC") == "1"

# ---------------------------------------------------------------- paths
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = DATA_DIR / "exports"
SAMPLE_LOG_DIR = DATA_DIR / "sample_logs"
APP_LOG_FILE = DATA_DIR / "systemwatch.log"
EVENTS_FILE = DATA_DIR / "events.jsonl"

for _d in (DATA_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------- sampling
DEFAULT_REFRESH_SECONDS = 2
MIN_REFRESH_SECONDS = 1
MAX_REFRESH_SECONDS = 30
HISTORY_SIZE = 300          # samples kept in memory (300 x 2 s = 10 min)

# ----------------------------------------------------------- thresholds
# (warning, critical) in percent. Editable at runtime from the sidebar.
DEFAULT_THRESHOLDS = {
    "cpu":  {"warning": 75.0, "critical": 90.0},
    "ram":  {"warning": 80.0, "critical": 92.0},
    "disk": {"warning": 85.0, "critical": 95.0},
}

# Seconds before the same metric/severity may raise another event.
ALERT_COOLDOWN_SECONDS = 60

# Statistical spike detection on CPU history (z-score method).
ANOMALY_WINDOW = 30         # samples used as the baseline
ANOMALY_Z_SCORE = 3.0       # how many std-devs counts as abnormal
ANOMALY_MIN_DELTA = 20.0    # ignore tiny spikes on an idle machine (percentage points)

# ------------------------------------------------------------ processes
TOP_PROCESS_COUNT = 10

# --------------------------------------------------------- log analysis
# Aliases found in real logs mapped to one canonical level.
LEVEL_ALIASES = {
    "CRITICAL": "CRITICAL", "FATAL": "CRITICAL", "CRIT": "CRITICAL", "EMERG": "CRITICAL",
    "ALERT": "CRITICAL",
    "ERROR": "ERROR", "ERR": "ERROR", "SEVERE": "ERROR",
    "WARNING": "WARNING", "WARN": "WARNING",
    "INFO": "INFO", "NOTICE": "INFO",
    "DEBUG": "DEBUG", "TRACE": "DEBUG",
}
LEVEL_ORDER = ["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "UNKNOWN"]

# Keyword -> category. First match wins, so put specific categories first.
ERROR_CATEGORIES = {
    "Database":        ["database", "sql", "deadlock", "query", "postgres", "mysql", "oracle"],
    "Auth / Security": ["auth", "login", "password", "credential", "token", "unauthorized",
                        "401", "403", "certificate", "tls", "ssl"],
    "Timeout":         ["timeout", "timed out", "deadline"],
    "Network":         ["connection", "network", "socket", "dns", "host", "refused", "unreachable",
                        "port", "upstream", "link down", "packet"],
    "Disk / IO":       ["disk", "i/o", "io error", "no space", "file not found", "filesystem",
                        "file system", "write failed", "read-only"],
    "Memory":          ["memory", "out of memory", "oom", "heap", "allocation"],
    "Permission":      ["permission", "access denied", "forbidden", "privilege"],
    "Service":         ["service", "daemon", "restart", "crash", "stopped", "unavailable", "503",
                        "core dumped", "signal", "exited"],
    "Performance":     ["slow", "degraded", "latency", "response time", "high load"],
}
DEFAULT_CATEGORY = "Application"

MAX_LOG_UPLOAD_MB = 50
