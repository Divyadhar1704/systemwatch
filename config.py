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
    # Swap = the Windows page file. Heavy use means RAM is full and the OS is
    # moving memory pages to disk, which makes everything slow.
    "swap": {"warning": 50.0, "critical": 80.0},
}

# Seconds before the same metric/severity may raise another event.
ALERT_COOLDOWN_SECONDS = 60

# Statistical spike detection on CPU history (z-score method).
ANOMALY_WINDOW = 30         # samples used as the baseline
ANOMALY_Z_SCORE = 3.0       # how many std-devs counts as abnormal
ANOMALY_MIN_DELTA = 20.0    # ignore tiny spikes on an idle machine (percentage points)

# ------------------------------------------------------------ processes
TOP_PROCESS_COUNT = 10

# -------------------------------------------------------------- network
# Names shown next to well-known listening ports.
WELL_KNOWN_PORTS = {
    22: "SSH", 53: "DNS", 80: "HTTP", 135: "Windows RPC", 139: "NetBIOS", 443: "HTTPS",
    445: "SMB file sharing", 1433: "SQL Server", 3306: "MySQL", 3389: "Remote Desktop",
    5040: "Windows CDP", 5432: "PostgreSQL", 5355: "LLMNR", 6379: "Redis", 8501: "Streamlit",
}

# Services checked for reachability: (display name, host, TCP port).
# A fixed list on purpose: on the public demo, visitors must not be able to make
# the server connect to hosts of their choice (that would turn it into a port scanner).
# Port 443 (HTTPS) is used because many networks block outbound TCP 53 to public
# DNS servers; tested: 8.8.8.8:53 and 1.1.1.1 timed out on a campus network.
REACHABILITY_TARGETS = [
    ("Google", "8.8.8.8", 443),
    ("GitHub", "github.com", 443),
    ("PyPI", "pypi.org", 443),
]
REACHABILITY_TIMEOUT_SECONDS = 2.0   # per target; a down host costs at most this long
REACHABILITY_INTERVAL_SECONDS = 30
SLOW_CONNECT_MS = 300                # connect time above this is shown as "slow"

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
