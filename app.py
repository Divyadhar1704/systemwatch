"""SystemWatch - Streamlit entry point.

Run with:  streamlit run app.py

This file only does layout and wiring. All data collection, analysis and
export logic lives in the monitoring/, analyzer/ and utils/ packages.
"""
import time
from datetime import datetime

import pandas as pd
import psutil
import streamlit as st

import config
from analyzer import log_parser as lp
from analyzer.anomaly_detector import AnomalyDetector, load_event_history
from monitoring import network_monitor as nm
from monitoring import process_monitor as pm
from monitoring import system_metrics as sm
from ui import charts
from ui import components as ui
from utils import data_export as dx
from utils.logger import get_logger

log = get_logger("app")

st.set_page_config(page_title="SystemWatch", page_icon="🖥️", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)

PLOT_CONFIG = {"displayModeBar": False}
SEVERITY_LABEL = {"CRITICAL": "■ CRITICAL", "WARNING": "▲ WARNING", "INFO": "● RESOLVED"}


# ---------------------------------------------------------------- state
def init_state():
    ss = st.session_state
    if "collector" in ss:
        return
    ss.collector = sm.MetricsCollector()
    ss.processes = pm.ProcessMonitor()
    ss.detector = AnomalyDetector()
    ss.system_info = sm.get_system_info()
    ss.session_start = datetime.now()
    ss.last_snapshot = None
    time.sleep(0.5)   # give the first CPU/network delta a real measuring window
    log.info("Dashboard session started on %s", ss.system_info["hostname"])


init_state()
ss = st.session_state
info = ss.system_info


# --------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### Monitoring")
    auto_refresh = st.toggle("Auto-refresh", value=True)
    interval = st.slider("Refresh interval (seconds)", config.MIN_REFRESH_SECONDS,
                         config.MAX_REFRESH_SECONDS, config.DEFAULT_REFRESH_SECONDS,
                         disabled=not auto_refresh)
    st.button("Refresh now", width="stretch")

    st.markdown("### Alert thresholds")
    st.caption("Drag both handles: left = warning, right = critical.")
    thresholds = {}
    for metric, label in (("cpu", "CPU"), ("ram", "RAM"), ("disk", "Disk"), ("swap", "Swap / page file")):
        d = config.DEFAULT_THRESHOLDS[metric]
        warn, crit = st.slider(f"{label} (%)", 10, 100, (int(d["warning"]), int(d["critical"])),
                               key=f"thr_{metric}")
        thresholds[metric] = {"warning": float(warn), "critical": float(crit)}
    try:
        ss.detector.set_thresholds(thresholds)
    except ValueError as exc:
        st.error(str(exc))

    st.markdown("### System")
    st.markdown(
        f"**{info['hostname']}**  \n{info['os']} (build {info['os_version']})  \n"
        f"{info['architecture']} · {info['physical_cores']} cores / {info['logical_cores']} threads  \n"
        f"Booted {info['boot_time']:%Y-%m-%d %H:%M}  \nPython {info['python']}"
    )
    if st.button("Reset session data", width="stretch"):
        ss.collector.history.clear()
        ss.detector.events.clear()
        st.toast("Metric history and session events cleared")

st.markdown(ui.header(info["hostname"], info["os"],
                      f"{info['physical_cores']} cores / {info['logical_cores']} threads",
                      f"{info['boot_time']:%d %b %Y %H:%M}"), unsafe_allow_html=True)
if config.PUBLIC_MODE:
    st.info("**Public demo:** these live metrics come from the cloud server that runs this app, "
            "not from your computer. A web page cannot read your PC. To monitor your own "
            "machine, run SystemWatch locally (see the GitHub README). The Log Analyzer "
            "works on any log file you upload.", icon="ℹ️")

tab_dash, tab_proc, tab_net, tab_logs, tab_alerts, tab_reports = st.tabs(
    ["Dashboard", "Processes", "Network", "Log Analyzer", "Alerts & Events", "Reports"])

run_every = interval if auto_refresh else None


# ------------------------------------------------------------- dashboard
def current_values(snap: dict) -> dict:
    return {
        "cpu": snap["cpu"]["percent"],
        "ram": snap["memory"]["percent"],
        "disk": snap["max_disk"]["percent"] if snap["max_disk"] else 0.0,
        "swap": snap["memory"]["swap_percent"],
    }


@st.fragment(run_every=run_every)
def live_dashboard():
    try:
        snap = ss.collector.collect()
    except Exception as exc:   # never let one failed sample kill the dashboard
        log.exception("Metric collection failed")
        st.error(f"Metric collection failed: {exc}")
        return
    ss.last_snapshot = snap
    hist = ss.collector.history_frame()
    values = current_values(snap)

    baseline = {"cpu": hist["cpu_percent"].iloc[:-1].tolist(),
                "ram": hist["ram_percent"].iloc[:-1].tolist()}
    for event in ss.detector.check(values, snap["timestamp"], baseline):
        icon = {"CRITICAL": "🚨", "WARNING": "⚠️"}.get(event.severity, "✅")
        st.toast(event.message, icon=icon)
    status = ss.detector.status(values)

    problems = [(m, s) for m, s in status.items() if s != "OK"]
    if problems:
        text = " · ".join(f"{m.upper()} {values[m]:.1f}% ({s})" for m, s in problems)
        if any(s == "CRITICAL" for _, s in problems):
            st.error(f"**Critical resource usage:** {text}", icon="🚨")
        else:
            st.warning(f"**High resource usage:** {text}", icon="⚠️")

    mem, net, disk = snap["memory"], snap["network"], snap["max_disk"]
    thr = ss.detector.thresholds
    cards = [
        ui.kpi_card("CPU", f"{values['cpu']:.1f}%",
                    f"{info['logical_cores']} threads · warn {thr['cpu']['warning']:.0f}%",
                    status["cpu"], values["cpu"], charts.SERIES["cpu"]),
        ui.kpi_card("Memory", f"{values['ram']:.1f}%",
                    f"{sm.bytes_to_human(mem['used'])} of {sm.bytes_to_human(mem['total'])} · "
                    f"{sm.bytes_to_human(mem['available'])} free",
                    status["ram"], values["ram"], charts.SERIES["ram"]),
        ui.kpi_card("Disk", f"{values['disk']:.1f}%",
                    f"{disk['mountpoint']} · {sm.bytes_to_human(disk['free'])} free" if disk else "No disks",
                    status["disk"], values["disk"], charts.SERIES["cpu"]),
        ui.kpi_card("Network", f"↓ {sm.bytes_to_human(net['recv_rate'])}/s",
                    f"↑ {sm.bytes_to_human(net['sent_rate'])}/s · "
                    f"total ↓ {sm.bytes_to_human(net['bytes_recv'])}",
                    accent=charts.SERIES["recv"]),
        ui.kpi_card("Uptime", sm.format_uptime(snap["uptime"]),
                    f"since {info['boot_time']:%d %b %H:%M} · {len(psutil.pids())} processes",
                    accent="#6f6f6f"),
        ui.kpi_card("Swap / page file", f"{values['swap']:.1f}%",
                    f"{sm.bytes_to_human(mem['swap_used'])} of {sm.bytes_to_human(mem['swap_total'])}"
                    if mem["swap_total"] else "No swap configured",
                    status["swap"], values["swap"], charts.SERIES["swap"]),
    ]
    for col, card in zip(st.columns(6), cards):
        col.markdown(card, unsafe_allow_html=True)

    st.caption(f"Last sample {snap['timestamp']:%H:%M:%S} · {len(hist)} samples in history "
               f"({'auto-refresh every ' + str(interval) + ' s' if auto_refresh else 'auto-refresh off'})")

    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="sw-section">CPU utilization</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.time_series(
            hist, [("cpu_percent", "CPU", charts.SERIES["cpu"])], y_suffix="%", y_range=[0, 100],
            fill=True, thresholds=[(thr["cpu"]["warning"], "warning", charts.STATUS["WARNING"]),
                                   (thr["cpu"]["critical"], "critical", charts.STATUS["CRITICAL"])]),
            width="stretch", config=PLOT_CONFIG, key="cpu_chart")
    with c2:
        st.markdown('<div class="sw-section">Memory utilization</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.time_series(
            hist, [("ram_percent", "RAM", charts.SERIES["ram"])], y_suffix="%", y_range=[0, 100],
            fill=True, thresholds=[(thr["ram"]["warning"], "warning", charts.STATUS["WARNING"]),
                                   (thr["ram"]["critical"], "critical", charts.STATUS["CRITICAL"])]),
            width="stretch", config=PLOT_CONFIG, key="ram_chart")

    c3, c4 = st.columns(2)
    with c3:
        st.markdown('<div class="sw-section">Network traffic</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.time_series(
            hist, [("net_recv_kbps", "Received", charts.SERIES["recv"]),
                   ("net_sent_kbps", "Sent", charts.SERIES["sent"])], y_suffix=" KB/s"),
            width="stretch", config=PLOT_CONFIG, key="net_chart")
    with c4:
        st.markdown('<div class="sw-section">Disk I/O</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.time_series(
            hist, [("disk_read_kbps", "Read", charts.SERIES["read"]),
                   ("disk_write_kbps", "Write", charts.SERIES["write"])], y_suffix=" KB/s"),
            width="stretch", config=PLOT_CONFIG, key="diskio_chart")

    c5, c6 = st.columns(2)
    with c5:
        st.markdown('<div class="sw-section">Per-core load</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.per_core_bars(snap["cpu"]["per_core"]),
                        width="stretch", config=PLOT_CONFIG, key="core_chart")
    with c6:
        st.markdown('<div class="sw-section">Disk partitions</div>', unsafe_allow_html=True)
        if snap["disks"]:
            st.plotly_chart(charts.disk_bars(snap["disks"]), width="stretch",
                            config=PLOT_CONFIG, key="disk_chart")
            st.dataframe(pd.DataFrame([{
                "Drive": d["mountpoint"], "File system": d["fstype"],
                "Total": sm.bytes_to_human(d["total"]), "Free": sm.bytes_to_human(d["free"]),
                "Used %": d["percent"]} for d in snap["disks"]]),
                hide_index=True, width="stretch",
                column_config={"Used %": st.column_config.ProgressColumn(
                    "Used %", min_value=0, max_value=100, format="%.1f%%")})
        else:
            st.info("No readable disk partitions found.")


with tab_dash:
    live_dashboard()


# ------------------------------------------------------------- processes
SORT_OPTIONS = {"CPU %": "cpu_percent", "Memory (MB)": "memory_mb", "Threads": "threads", "PID": "pid"}


@st.fragment
def processes_panel():
    c1, c2, c3 = st.columns([3, 1.4, 1])
    query = c1.text_input("Filter by process name", placeholder="e.g. chrome, python, svchost")
    sort_label = c2.selectbox("Sort by", list(SORT_OPTIONS))
    c3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
    c3.button("Refresh", key="proc_refresh", width="stretch")

    try:
        df = ss.processes.snapshot()
    except Exception as exc:
        log.exception("Process snapshot failed")
        st.error(f"Could not read the process list: {exc}")
        return

    summary = pm.status_summary(df)
    top = df.iloc[0] if not df.empty else None
    cards = [
        ui.kpi_card("Processes", str(summary["total"]),
                    " · ".join(f"{k} {v}" for k, v in summary["by_status"].items())),
        ui.kpi_card("Threads", f"{summary['threads']:,}", "across all processes", accent="#6f6f6f"),
        ui.kpi_card("Top CPU", top["name"] if top is not None else "-",
                    f"{top['cpu_percent']:.1f}% · PID {top['pid']}" if top is not None else "",
                    accent=charts.SERIES["cpu"]),
        ui.kpi_card("Top memory", df.nlargest(1, "memory_mb").iloc[0]["name"] if not df.empty else "-",
                    f"{df['memory_mb'].max():,.0f} MB" if not df.empty else "", accent=charts.SERIES["ram"]),
    ]
    for col, card in zip(st.columns(4), cards):
        col.markdown(card, unsafe_allow_html=True)

    g1, g2 = st.columns(2)
    top_cpu = pm.top_processes(df, "cpu_percent")
    top_mem = pm.top_processes(df, "memory_mb")
    with g1:
        st.markdown('<div class="sw-section">Top 10 by CPU</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.horizontal_bars(
            [f"{n} ({p})" for n, p in zip(top_cpu["name"], top_cpu["pid"])], top_cpu["cpu_percent"],
            charts.SERIES["cpu"], "%"), width="stretch", config=PLOT_CONFIG, key="proc_cpu")
    with g2:
        st.markdown('<div class="sw-section">Top 10 by memory</div>', unsafe_allow_html=True)
        st.plotly_chart(charts.horizontal_bars(
            [f"{n} ({p})" for n, p in zip(top_mem["name"], top_mem["pid"])], top_mem["memory_mb"],
            charts.SERIES["ram"], " MB"), width="stretch", config=PLOT_CONFIG, key="proc_mem")

    view = df
    if query:
        view = df[df["name"].str.contains(query, case=False, regex=False)]
    view = view.sort_values(SORT_OPTIONS[sort_label], ascending=SORT_OPTIONS[sort_label] == "pid")
    st.markdown(f'<div class="sw-section">Process table</div>'
                f'<div class="sw-caption">{len(view)} of {len(df)} processes. CPU % is a share of the '
                f'whole machine (all cores = 100%).</div>', unsafe_allow_html=True)
    st.dataframe(view, hide_index=True, width="stretch", height=420, column_config={
        "pid": st.column_config.NumberColumn("PID", format="%d"),
        "name": "Name", "user": "User", "status": "Status",
        "cpu_percent": st.column_config.ProgressColumn("CPU %", min_value=0, max_value=100, format="%.1f%%"),
        "memory_mb": st.column_config.NumberColumn("Memory (MB)", format="%.1f"),
        "memory_percent": st.column_config.NumberColumn("Memory %", format="%.2f%%"),
        "threads": "Threads",
        "started": st.column_config.DatetimeColumn("Started", format="YYYY-MM-DD HH:mm"),
    })

    if config.PUBLIC_MODE:
        st.caption("Process termination is disabled on the public demo.")
        return
    with st.expander("Terminate a process"):
        st.caption("Sends a terminate signal. System processes need administrator rights.")
        k1, k2, k3 = st.columns([1, 2, 1])
        pid = k1.number_input("PID", min_value=1, step=1, value=None, placeholder="PID")
        name = df.loc[df["pid"] == pid, "name"].iloc[0] if pid and (df["pid"] == pid).any() else None
        confirm = k2.checkbox(f"I confirm terminating {name or 'this process'}", disabled=name is None)
        if k3.button("Terminate", type="primary", disabled=not confirm):
            ok, msg = pm.kill_process(int(pid))
            (st.success if ok else st.error)(msg)


with tab_proc:
    processes_panel()


# --------------------------------------------------------------- network
@st.fragment
def network_panel():
    st.button("Refresh", key="net_refresh")
    snap = ss.last_snapshot
    if snap:
        n = snap["network"]
        cards = [
            ui.kpi_card("Received (since boot)", sm.bytes_to_human(n["bytes_recv"]),
                        f"{n['packets_recv']:,} packets", accent=charts.SERIES["recv"]),
            ui.kpi_card("Sent (since boot)", sm.bytes_to_human(n["bytes_sent"]),
                        f"{n['packets_sent']:,} packets", accent=charts.SERIES["sent"]),
            ui.kpi_card("Errors in / out", f"{n['errin']} / {n['errout']}",
                        "interface-level packet errors", accent="#6f6f6f"),
            ui.kpi_card("Dropped in / out", f"{n['dropin']} / {n['dropout']}",
                        "packets discarded", accent="#6f6f6f"),
        ]
        for col, card in zip(st.columns(4), cards):
            col.markdown(card, unsafe_allow_html=True)

    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown('<div class="sw-section">Network interfaces</div>', unsafe_allow_html=True)
        try:
            ifaces = pd.DataFrame(sm.get_network_interfaces())
            ifaces["is_up"] = ifaces["is_up"].map({True: "● Up", False: "○ Down"})
            st.dataframe(ifaces, hide_index=True, width="stretch", column_config={
                "interface": "Interface", "ipv4": "IPv4", "mac": "MAC address", "is_up": "Link",
                "speed_mbps": st.column_config.NumberColumn("Speed (Mbps)"), "mtu": "MTU"})
        except Exception as exc:
            st.error(f"Could not read interfaces: {exc}")
    with c2:
        st.markdown('<div class="sw-section">TCP connections by state</div>', unsafe_allow_html=True)
        conns = sm.get_connection_summary()
        if "error" in conns:
            st.warning(conns["error"])
        elif conns:
            st.plotly_chart(charts.horizontal_bars(list(conns), list(conns.values()),
                                                   charts.SERIES["sent"], height=280),
                            width="stretch", config=PLOT_CONFIG, key="conn_chart")
            st.caption("ESTABLISHED = active sessions · LISTEN = open server ports · "
                       "TIME_WAIT / CLOSE_WAIT = connections being torn down")

    st.markdown('<div class="sw-section">Listening ports</div>'
                '<div class="sw-caption">Programs waiting for incoming TCP connections. '
                '"All interfaces" means other machines can try to connect (if the firewall allows it); '
                '"This computer only" means 127.0.0.1 / ::1.</div>', unsafe_allow_html=True)
    try:
        ports = pd.DataFrame(nm.get_listening_ports())
    except (psutil.AccessDenied, OSError) as exc:
        log.warning("Listening ports unavailable: %s", exc)
        st.warning(f"Listening ports unavailable: {exc}")
    else:
        if ports.empty:
            st.info("No listening TCP ports found.")
        else:
            st.dataframe(ports, hide_index=True, width="stretch", height=300, column_config={
                "port": st.column_config.NumberColumn("Port", format="%d"),
                "address": "Local address", "exposure": "Reachable from", "service": "Known service",
                "pid": st.column_config.NumberColumn("PID", format="%d"), "process": "Process"})


def target_card(r: dict) -> str:
    if not r["reachable"]:
        return ui.kpi_card(r["name"], "Unreachable", f"{r['target']} · {r['error']}", "CRITICAL")
    status = "WARNING" if r["connect_ms"] > config.SLOW_CONNECT_MS else "OK"
    return ui.kpi_card(r["name"], f"{r['connect_ms']:.0f} ms",
                       f"{r['target']} → {r['ip']} · DNS {r['dns_ms']:.0f} ms", status)


@st.fragment(run_every=config.REACHABILITY_INTERVAL_SECONDS if auto_refresh else None)
def reachability_panel():
    st.markdown('<div class="sw-section">Service reachability</div>'
                f'<div class="sw-caption">TCP connect test from this machine every '
                f'{config.REACHABILITY_INTERVAL_SECONDS} s. The big number is the TCP handshake time; '
                f'above {config.SLOW_CONNECT_MS} ms is marked slow. An unreachable target raises a '
                'critical alert.</div>', unsafe_allow_html=True)
    results = nm.check_all()
    for event in ss.detector.check_targets(results):
        st.toast(event.message, icon="🚨" if event.severity == "CRITICAL" else "✅")
    if not results:
        st.info("No targets configured in config.REACHABILITY_TARGETS.")
        return
    for col, r in zip(st.columns(len(results)), results):
        col.markdown(target_card(r), unsafe_allow_html=True)


@st.fragment
def probe_panel():
    # Local only: on a public server, free input would let visitors use it as a port scanner.
    with st.expander("Test any host and port"):
        c1, c2, c3 = st.columns([3, 1, 1])
        host = c1.text_input("Host name or IP", placeholder="e.g. example.com", key="probe_host").strip()
        port = c2.number_input("Port", min_value=1, max_value=65535, value=443, key="probe_port")
        c3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        if c3.button("Test", width="stretch", disabled=not host):
            r = nm.check_target(host, host, int(port))
            if r["reachable"]:
                st.success(f"{r['target']} is reachable: {r['ip']}, DNS {r['dns_ms']:.0f} ms, "
                           f"connect {r['connect_ms']:.0f} ms")
            else:
                st.error(f"{r['target']}: {r['error']}")


with tab_net:
    reachability_panel()
    if not config.PUBLIC_MODE:
        probe_panel()
    network_panel()


# ---------------------------------------------------------- log analyzer
@st.cache_data(show_spinner="Parsing log file...")
def parse_log_bytes(raw: bytes) -> pd.DataFrame:
    return lp.parse_text(lp.decode_bytes(raw))


def load_log_source() -> tuple[bytes | None, str]:
    source = st.radio("Log source", ["Upload a file", "Sample logs", "SystemWatch's own log"],
                      horizontal=True)
    if source == "Upload a file":
        up = st.file_uploader("Upload a log file (.log, .txt, .out)", type=["log", "txt", "out"])
        if up is None:
            return None, ""
        if up.size > config.MAX_LOG_UPLOAD_MB * 1024**2:
            st.error(f"File is larger than {config.MAX_LOG_UPLOAD_MB} MB.")
            return None, ""
        return up.getvalue(), up.name
    if source == "Sample logs":
        files = sorted(config.SAMPLE_LOG_DIR.glob("*.log"))
        if not files:
            st.warning("No sample logs found in data/sample_logs/.")
            return None, ""
        chosen = st.selectbox("Sample file", files, format_func=lambda p: p.name)
        return chosen.read_bytes(), chosen.name
    if not config.APP_LOG_FILE.exists():
        st.info("The application log is empty so far.")
        return None, ""
    return config.APP_LOG_FILE.read_bytes(), config.APP_LOG_FILE.name


with tab_logs:
    raw, source_name = load_log_source()
    if raw is not None:
        try:
            entries = parse_log_bytes(raw)
        except Exception as exc:
            log.exception("Log parsing failed for %s", source_name)
            st.error(f"Could not parse {source_name}: {exc}")
            entries = None

        if entries is not None and entries.empty:
            st.info("The file contains no log entries.")
        elif entries is not None:
            summary = lp.summarize(entries)
            counts = summary["level_counts"]
            log.info("Analyzed log %s: %d entries, %d errors", source_name,
                     summary["total_entries"], counts.get("ERROR", 0))
            cards = [
                ui.kpi_card("Entries", f"{summary['total_entries']:,}",
                            f"{summary['unparsed_timestamps']} without timestamp", accent="#6f6f6f"),
                ui.kpi_card("Critical", str(counts.get("CRITICAL", 0)), "fatal / critical",
                            accent=charts.LEVEL_COLORS["CRITICAL"]),
                ui.kpi_card("Errors", str(counts.get("ERROR", 0)), f"{summary['unique_error_signatures']} "
                            "unique error types", accent=charts.LEVEL_COLORS["ERROR"]),
                ui.kpi_card("Warnings", str(counts.get("WARNING", 0)), "", accent=charts.LEVEL_COLORS["WARNING"]),
                ui.kpi_card("Info", str(counts.get("INFO", 0)), f"debug {counts.get('DEBUG', 0)}",
                            accent=charts.LEVEL_COLORS["INFO"]),
                ui.kpi_card("Error rate", f"{summary['error_rate_percent']}%", "errors + critical / all",
                            accent="#6f6f6f"),
            ]
            for col, card in zip(st.columns(6), cards):
                col.markdown(card, unsafe_allow_html=True)
            if summary["start"] is not None:
                st.caption(f"**{source_name}** · {summary['start']:%Y-%m-%d %H:%M:%S} → "
                           f"{summary['end']:%Y-%m-%d %H:%M:%S}")

            g1, g2 = st.columns([3, 2])
            with g1:
                st.markdown('<div class="sw-section">Log activity over time</div>', unsafe_allow_html=True)
                tl = lp.timeline(entries)
                if tl.empty:
                    st.info("No timestamps found, so no timeline can be drawn.")
                else:
                    st.plotly_chart(charts.log_timeline(tl), width="stretch",
                                    config=PLOT_CONFIG, key="log_timeline")
            with g2:
                st.markdown('<div class="sw-section">Problems by category</div>', unsafe_allow_html=True)
                cc = lp.category_counts(entries)
                if cc.empty:
                    st.success("No warnings or errors found.")
                else:
                    st.plotly_chart(charts.category_bars(cc), width="stretch",
                                    config=PLOT_CONFIG, key="log_categories")

            st.markdown('<div class="sw-section">Most frequent errors</div>'
                        '<div class="sw-caption">Messages are grouped by signature: IPs, numbers and IDs '
                        'are replaced so repeats of the same problem count together.</div>',
                        unsafe_allow_html=True)
            top = lp.top_errors(entries, n=15)
            if top.empty:
                st.success("No ERROR or CRITICAL entries.")
            else:
                st.dataframe(top, hide_index=True, width="stretch", column_config={
                    "signature": st.column_config.TextColumn("Error signature", width="large"),
                    "level": "Level", "category": "Category",
                    "count": st.column_config.ProgressColumn("Count", min_value=0,
                                                             max_value=int(top["count"].max()), format="%d"),
                    "first_seen": st.column_config.DatetimeColumn("First seen", format="MM-DD HH:mm:ss"),
                    "last_seen": st.column_config.DatetimeColumn("Last seen", format="MM-DD HH:mm:ss"),
                    "example": None,
                })

            st.markdown('<div class="sw-section">Log explorer</div>', unsafe_allow_html=True)
            f1, f2, f3 = st.columns([2, 2, 3])
            present = [lvl for lvl in config.LEVEL_ORDER if lvl in set(entries["level"])]
            levels = f1.multiselect("Levels", present,
                                    default=[x for x in present if x in lp.PROBLEM_LEVELS] or present)
            cats = sorted(c for c in entries["category"].unique() if c != "-")
            sel_cats = f2.multiselect("Categories", cats)
            text = f3.text_input("Search messages", placeholder="e.g. timeout, 10.0.2.15")
            view = entries[entries["level"].isin(levels)]
            if sel_cats:
                view = view[view["category"].isin(sel_cats)]
            if text:
                view = view[view["message"].str.contains(text, case=False, regex=False)]
            st.dataframe(view.drop(columns=["signature"]), hide_index=True, width="stretch", height=380,
                         column_config={
                             "line_no": st.column_config.NumberColumn("Line", format="%d"),
                             "timestamp": st.column_config.DatetimeColumn("Timestamp",
                                                                          format="YYYY-MM-DD HH:mm:ss"),
                             "level": "Level", "source": "Source", "category": "Category",
                             "message": st.column_config.TextColumn("Message", width="large"),
                             "details": st.column_config.TextColumn("Stack trace / details")})

            traces = entries[entries["details"] != ""]
            if not traces.empty:
                with st.expander(f"Stack traces and multi-line entries ({len(traces)})"):
                    for _, row in traces.iterrows():
                        st.markdown(f"**Line {row['line_no']}** · {row['level']} · {row['message']}")
                        st.code(row["details"], language="text")

            report = dx.build_log_report(source_name, summary, top, cc)
            d1, d2, d3 = st.columns(3)
            d1.download_button("Download filtered entries (CSV)", dx.export_log_entries(view, save=False)[0],
                               f"log_entries_{source_name}.csv", "text/csv", width="stretch")
            d2.download_button("Download error summary (CSV)", dx.dataframe_to_csv(top, "", save=False)[0],
                               f"top_errors_{source_name}.csv", "text/csv", width="stretch")
            d3.download_button("Download full report (JSON)", dx.export_log_report_json(report, save=False)[0],
                               f"log_report_{source_name}.json", "application/json", width="stretch")


# --------------------------------------------------------- alerts/events
def events_frame(events: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(events, columns=["timestamp", "metric", "severity", "event_type",
                                       "value", "threshold", "message"])
    df["severity"] = df["severity"].map(SEVERITY_LABEL).fillna(df["severity"])
    df["metric"] = df["metric"].str.upper()
    return df


@st.fragment(run_every=run_every)
def alerts_panel():
    snap = ss.last_snapshot
    if snap:
        values = current_values(snap)
        status = ss.detector.status(values)
        thr = ss.detector.thresholds
        cards = [ui.kpi_card(f"{label} status", f"{values[m]:.1f}%",
                             f"warning {thr[m]['warning']:.0f}% · critical {thr[m]['critical']:.0f}%",
                             status[m], values[m])
                 for m, label in (("cpu", "CPU"), ("ram", "RAM"), ("disk", "Disk"), ("swap", "Swap"))]
        session_events = list(ss.detector.events)
        cards.append(ui.kpi_card("Events this session", str(len(session_events)),
                                 f"{sum(e.severity == 'CRITICAL' for e in session_events)} critical",
                                 accent="#6f6f6f"))
        for col, card in zip(st.columns(5), cards):
            col.markdown(card, unsafe_allow_html=True)

    st.markdown('<div class="sw-section">Session events</div>'
                '<div class="sw-caption">Threshold breaches, statistical spikes (z-score) and recoveries. '
                f'Repeats of the same alert are suppressed for {config.ALERT_COOLDOWN_SECONDS} s.</div>',
                unsafe_allow_html=True)
    recent = ss.detector.recent_events()
    if recent:
        st.dataframe(events_frame(recent), hide_index=True, width="stretch", key="session_events")
    else:
        st.success("No alerts in this session. Lower a threshold in the sidebar, or run "
                   "`python tools/stress_cpu.py` to see alerts fire.")


with tab_alerts:
    alerts_panel()
    st.markdown('<div class="sw-section">Event history (all sessions)</div>'
                f'<div class="sw-caption">Persisted in {config.EVENTS_FILE.name}</div>', unsafe_allow_html=True)
    history = load_event_history()
    if history:
        st.dataframe(events_frame(history), hide_index=True, width="stretch", height=300)
        h1, h2 = st.columns([1, 1])
        h1.download_button("Download event history (CSV)", dx.export_events(history, save=False)[0],
                           "events.csv", "text/csv", width="stretch")
        if h2.button("Clear event history", width="stretch"):
            config.EVENTS_FILE.unlink(missing_ok=True)
            log.info("Event history cleared by user")
            st.rerun()
    else:
        st.caption("No persisted events yet.")


# --------------------------------------------------------------- reports
@st.fragment
def reports_panel():
    # Not auto-refreshed on purpose: regenerating download buttons every few
    # seconds can invalidate a download the user is clicking.
    r1, r2 = st.columns([1, 5])
    r1.button("Refresh report", key="report_refresh", width="stretch")
    hist = ss.collector.history_frame()
    if hist.empty:
        st.info("No samples collected yet.")
        return
    r2.caption(f"Report generated at {datetime.now():%H:%M:%S} from {len(hist)} samples. "
               "Press Refresh report to include the latest data.")
    duration = hist["timestamp"].iloc[-1] - hist["timestamp"].iloc[0]
    events = ss.detector.recent_events(limit=500)
    cards = [
        ui.kpi_card("Samples", f"{len(hist)}", f"max {config.HISTORY_SIZE} kept", accent="#6f6f6f"),
        ui.kpi_card("Window", sm.format_uptime(duration) if duration.total_seconds() >= 60
                    else f"{duration.total_seconds():.0f}s",
                    f"{hist['timestamp'].iloc[0]:%H:%M:%S} → {hist['timestamp'].iloc[-1]:%H:%M:%S}",
                    accent="#6f6f6f"),
        ui.kpi_card("Avg / peak CPU", f"{hist['cpu_percent'].mean():.1f}%",
                    f"peak {hist['cpu_percent'].max():.1f}%", accent=charts.SERIES["cpu"]),
        ui.kpi_card("Avg / peak RAM", f"{hist['ram_percent'].mean():.1f}%",
                    f"peak {hist['ram_percent'].max():.1f}%", accent=charts.SERIES["ram"]),
        ui.kpi_card("Events", str(len(events)), "this session", accent="#6f6f6f"),
    ]
    for col, card in zip(st.columns(5), cards):
        col.markdown(card, unsafe_allow_html=True)

    st.markdown('<div class="sw-section">Summary statistics</div>', unsafe_allow_html=True)
    st.dataframe(dx.metrics_summary(hist), hide_index=True, width="stretch")

    d1, d2, d3 = st.columns(3)
    d1.download_button("Download metrics (CSV)", dx.export_metrics(hist, save=False)[0],
                       f"metrics_{datetime.now():%Y%m%d_%H%M%S}.csv", "text/csv", width="stretch")
    d2.download_button("Download session events (CSV)", dx.export_events(events, save=False)[0],
                       "session_events.csv", "text/csv", width="stretch")
    if d3.button("Save reports to data/exports", width="stretch"):
        saved = [dx.export_metrics(hist)[1], dx.export_events(events)[1],
                 dx.dataframe_to_csv(dx.metrics_summary(hist), "metrics_summary")[1]]
        st.success("Saved: " + ", ".join(p.name for p in saved if p))

    with st.expander("Raw metric history"):
        st.dataframe(hist.iloc[::-1], hide_index=True, width="stretch", height=300)


with tab_reports:
    reports_panel()
