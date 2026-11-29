# SystemWatch

**Intelligent System Monitoring & Log Analysis Platform**, built with Python, psutil, Streamlit, pandas and Plotly.

SystemWatch monitors a live machine (CPU, memory, disk, network, processes), raises alerts when resources cross configurable thresholds or spike abnormally, and analyzes log files to find, categorize and rank recurring errors. Every number on the dashboard comes from the operating system through `psutil`. Nothing is simulated.

**Live demo:** <https://systemwatch-divyadhar.streamlit.app/>. It monitors the cloud server it runs on (see [Public deployment](#public-deployment)); run it locally to monitor your own PC.

![Python](https://img.shields.io/badge/Python-3.13-3776AB) ![Streamlit](https://img.shields.io/badge/Streamlit-1.67-FF4B4B) ![Tests](https://img.shields.io/badge/tests-40%20passing-0aac23) ![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D4)

### Live dashboard
![SystemWatch dashboard](docs/dashboard.png)

### Log analyzer
![SystemWatch log analyzer](docs/log_analyzer.png)

---

## Features

| Area | What it does |
|---|---|
| **System monitoring** | Total and per-core CPU, RAM used/available, page file (swap), every disk partition, disk read/write throughput, network send/receive rate, packet errors/drops, uptime, boot time |
| **Dashboard** | Live KPI cards with status badges, CPU/RAM history with threshold lines, network and disk I/O graphs, per-core load, partition usage. Auto-refresh with a configurable interval |
| **Processes** | Searchable/sortable table of all processes (PID, user, status, CPU %, memory, threads, start time), top-10 CPU and memory charts, safe terminate with confirmation |
| **Network** | Interfaces with IPv4/MAC/link state/speed/MTU; TCP connections grouped by state (ESTABLISHED, LISTEN, TIME_WAIT, ...); **listening ports** with owning process and exposure (all interfaces vs this computer only); **service reachability**: TCP connect test to configured hosts every 30 s with DNS and handshake time, alert when a service goes down |
| **Log analysis** | Upload a log, or use the samples. Auto-detects 4 log formats, extracts timestamp/level/source, attaches stack traces to their parent entry, assigns errors to 10 categories, groups repeats by signature, and shows a timeline, category breakdown and searchable explorer |
| **Alerts** | Warning/critical thresholds for CPU, RAM, disk and swap / page file (editable live); statistical spike detection (z-score); unreachable-service alerts; 60 s cooldown against alert fatigue; RESOLVED events; toasts and banners; history persisted to `data/events.jsonl` |
| **Reporting** | Summary statistics (min/mean/p95/max), CSV export of metrics and events, CSV + JSON log analysis report |

## Architecture

```mermaid
flowchart LR
    OS[("Windows OS<br/>kernel counters")] -->|psutil| SM
    OS -->|psutil| PM
    LOGS[/"Log files<br/>upload / samples"/] --> LP

    subgraph monitoring
        SM["system_metrics.py<br/>MetricsCollector<br/>snapshots + rolling history"]
        PM["process_monitor.py<br/>ProcessMonitor"]
        NM["network_monitor.py<br/>listening ports,<br/>reachability checks"]
    end

    subgraph analyzer
        AD["anomaly_detector.py<br/>thresholds + z-score<br/>cooldown, events"]
        LP["log_parser.py<br/>parse → categorize → signature"]
    end

    subgraph utils
        EX["data_export.py<br/>CSV / JSON"]
        LG["logger.py<br/>rotating app log"]
    end

    OS -->|psutil, sockets| NM
    SM --> AD
    NM --> AD
    SM --> UI
    PM --> UI
    NM --> UI
    AD --> UI
    AD -->|events.jsonl| DATA[("data/")]
    LP --> UI
    UI["app.py + ui/<br/>Streamlit dashboard"] --> EX
    EX --> DATA
    LG --> DATA
    DATA -.->|"own log can be analyzed"| LP
    CFG["config.py<br/>thresholds, paths, rules"] -.-> monitoring & analyzer & utils
```

**Design principles**
- **One-way data flow:** OS → collectors → analysis → presentation. `app.py` never calls psutil directly, so every backend module can be tested without the UI.
- **Configuration in one place:** thresholds, refresh limits, log level aliases and error categories live in [config.py](config.py).
- **Fail soft:** an unreadable drive, a protected process or a corrupt log line is skipped and logged. It never crashes the dashboard.

## Project structure

```
systemwatch/
├── app.py                      Streamlit entry point: layout and wiring only
├── config.py                   All tunable settings
├── requirements.txt            Pinned, tested dependency versions
├── monitoring/
│   ├── system_metrics.py       CPU / memory / disk / network / uptime collection
│   ├── process_monitor.py      Process table, top consumers, terminate
│   └── network_monitor.py      Listening ports, service reachability checks
├── analyzer/
│   ├── log_parser.py           Multi-format log parsing and error analytics
│   └── anomaly_detector.py     Threshold + statistical alerting, event store
├── utils/
│   ├── data_export.py          CSV / JSON export, summary statistics
│   └── logger.py               Application logging (rotating file)
├── ui/
│   ├── charts.py               Plotly figure builders, color system
│   └── components.py           KPI cards, status badges, CSS
├── tools/stress_cpu.py         Generates real CPU load to demonstrate alerts
├── data/
│   ├── sample_logs/            application.log, web_server.log, syslog.log
│   └── exports/                Saved reports (created at runtime)
├── tests/                      40 pytest unit tests
└── .streamlit/config.toml      Dark theme, upload limit
```

## Module responsibilities

| Module | Responsibility | Key ideas |
|---|---|---|
| `monitoring/system_metrics.py` | Take a snapshot of the machine and keep the last 300 in a `deque` | psutil counters are **cumulative since boot**, so CPU %, network and disk rates are computed as the delta between two samples divided by the elapsed time |
| `monitoring/process_monitor.py` | List processes safely | `AccessDenied` / `NoSuchProcess` handled per process; per-process CPU divided by core count so 100% means the whole machine |
| `monitoring/network_monitor.py` | Listening ports and reachability | LISTEN sockets from `net_connections()`, exposure from the bind address (`0.0.0.0` = all interfaces, `127.0.0.1` = local only); reachability times the DNS lookup and the TCP handshake separately, so the error says *which* step failed (DNS, timeout, refused) |
| `analyzer/log_parser.py` | Turn raw text into a structured DataFrame | Regex timestamp detection per line, level aliases (`FATAL`→CRITICAL, `WARN`→WARNING), continuation lines, keyword categorization, **signature** normalization (IPs/numbers → placeholders) to count recurring errors |
| `analyzer/anomaly_detector.py` | Decide when something is abnormal | Static thresholds + z-score spike detection, unreachable-service alerts, cooldown, immediate escalation, recovery events, JSONL persistence |
| `utils/data_export.py` | Produce downloadable reports | Returns bytes for the browser; optional timestamped copy on disk; UTF-8 BOM so Excel opens CSVs correctly |
| `utils/logger.py` | Application logging | Standard format that SystemWatch's own analyzer can parse |
| `ui/` | Presentation | Fixed color per metric, status colors reserved for alerts, always paired with icon + label |
| `app.py` | Compose the pages | `st.fragment(run_every=N)` refreshes only the live panels; state kept in `st.session_state` |

## Run it on your own computer

The [live demo](https://systemwatch-divyadhar.streamlit.app/) shows the cloud server. To monitor **your own** laptop, run SystemWatch on it. Everything stays on your machine: the dashboard is served at `localhost` and nothing is uploaded.

**1. Install Python 3.13** from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **"Add python.exe to PATH"** in the installer. (Tested with 3.13; the pinned packages may not install on newer versions yet.)

**2. Get the code.** Either click the green **Code** button on this page → **Download ZIP** and unzip it, or use Git:

```bash
git clone https://github.com/Divyadhar1704/systemwatch.git
cd systemwatch
```

**3. Install and run.** Open a terminal in the `systemwatch` folder:

**Windows (PowerShell)**
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

**Linux / macOS**
```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

**4.** Your browser opens <http://localhost:8501> with your machine's live data. Stop it with `Ctrl+C` in the terminal. Next time, only the last command of step 3 is needed.

Developed and tested on Windows 11; also runs on Linux (the live demo). On macOS, the listening-ports table needs `sudo`, because macOS restricts other processes' connection info; everything else works without it.

**Demo: trigger real alerts.** In a second terminal:

```powershell
.\.venv\Scripts\python.exe tools\stress_cpu.py --seconds 30
```

CPU rises to ~100%, a critical toast and banner appear, the event is recorded, and a RESOLVED event follows when the load stops.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

The 40 tests cover the CPU calculation, value ranges on real hardware, a multi-threading regression, the public-mode terminate block, listening-port detection and reachability checks against real local sockets (open, closed, unresolvable host), all supported log formats, categorization, signature grouping, encoding detection, alert cooldown/escalation/recovery, spike detection, event persistence and export round-trips.

## Public deployment

SystemWatch can run as a public web demo (for example on Streamlit Community Cloud). Two things to understand:

- **It monitors the server, not the visitor.** psutil reads the machine the Python code runs on. A browser cannot read a visitor's CPU, memory or processes (the browser sandbox prevents it). To monitor your own PC, run SystemWatch locally. To monitor many machines, you would install an agent on each one (see *Possible extensions*).
- **Set `SYSTEMWATCH_PUBLIC=1` on any public server.** Public mode shows a notice explaining the above and disables process termination, both in the UI and inside `kill_process()`, so a visitor cannot kill processes on the host. It also hides the free-form "Test any host and port" box, so visitors cannot use the server as a port scanner; only the fixed targets in `config.REACHABILITY_TARGETS` are checked.

## Supported log formats

| Format | Example |
|---|---|
| Python / Java logging | `2026-11-28 08:21:37,902 ERROR [db] Database connection failed` |
| ISO-8601 | `2026-11-28T12:02:40Z [ERROR] nginx-proxy: connect() failed` |
| Syslog | `Nov 28 14:10:12 srv-app01 kernel: ERROR Out of memory` |
| Apache error | `[28/Nov/2026:14:10:12 +0000] [error] client denied` |

Lines with no timestamp and no level (stack traces) are attached to the previous entry. Files can be UTF-8, UTF-16 (common for Windows tools) or Latin-1.

## Configuration

Edit [config.py](config.py):
- `DEFAULT_THRESHOLDS`: warning/critical % for CPU, RAM, disk and swap (also adjustable live in the sidebar)
- `ALERT_COOLDOWN_SECONDS`, `ANOMALY_Z_SCORE`, `ANOMALY_WINDOW`: alert sensitivity
- `HISTORY_SIZE`: samples kept in memory
- `ERROR_CATEGORIES`: keyword rules for log categorization (first match wins)
- `REACHABILITY_TARGETS`, `REACHABILITY_INTERVAL_SECONDS`, `SLOW_CONNECT_MS`: services to check and how often
- `PUBLIC_MODE`: set by the `SYSTEMWATCH_PUBLIC=1` environment variable (see *Public deployment*)

## Troubleshooting

| Problem | Cause / fix |
|---|---|
| `An Application Control policy has blocked this file` | Windows 11 **Smart App Control** blocks unsigned binaries with no reputation. Use the pinned versions in `requirements.txt` and start Streamlit with `python -m streamlit` (the generated `streamlit.exe` launcher is blocked) |
| `Activate.ps1 cannot be loaded` | PowerShell execution policy. Activation isn't needed: the commands above call `.venv\Scripts\python.exe` directly |
| Some processes show no user / start time | Protected system processes. Run the terminal as Administrator for full visibility |
| `streamlit` is not recognized | Use `.\.venv\Scripts\python.exe -m streamlit run app.py` |

## Possible extensions

- Store metric history in SQLite for multi-day trends
- Send alerts by email or Slack webhook
- Monitor remote machines with a small agent that posts snapshots over HTTP
- Windows Event Log ingestion (`pywin32`)
- Windows service status monitoring (`psutil.win_service_iter()`)

## License

[MIT](LICENSE)
