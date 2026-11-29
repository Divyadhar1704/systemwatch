"""HTML building blocks (KPI cards, status badges) and the page stylesheet."""
import html

from ui.charts import STATUS

STATUS_ICON = {"OK": "●", "WARNING": "▲", "CRITICAL": "■"}

CSS = """
<style>
.block-container {padding-top: 3.6rem; padding-bottom: 2rem; max-width: 1500px;}
h1, h2, h3 {letter-spacing: -0.01em;}
.sw-header {display:flex; flex-wrap:wrap; align-items:flex-end; justify-content:space-between;
            gap:12px; border-bottom:1px solid #303030; padding-bottom:14px; margin-bottom:18px;}
.sw-title {font-size:1.7rem; font-weight:700; color:#efefef; line-height:1.1;}
.sw-title span {color:#338ced;}
.sw-sub {color:#9c9c9c; font-size:.9rem; margin-top:4px;}
.sw-meta {color:#9c9c9c; font-size:.85rem; text-align:right; font-variant-numeric:tabular-nums;}
.sw-meta b {color:#efefef; font-weight:600;}
.sw-card {background:#191919; border:1px solid rgba(255,255,255,.08); border-radius:10px;
          padding:14px 16px 12px; height:100%; border-left:3px solid var(--accent);}
.sw-card .label {color:#9c9c9c; font-size:.78rem; text-transform:uppercase; letter-spacing:.06em;
                 display:flex; justify-content:space-between; align-items:center;}
.sw-card .value {color:#efefef; font-size:clamp(1.15rem, 1.7vw, 1.85rem); font-weight:650; margin:4px 0 2px;
                 white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.sw-card .detail {color:#9c9c9c; font-size:.8rem; font-variant-numeric:tabular-nums;}
.sw-bar {height:4px; background:#303030; border-radius:2px; margin-top:10px; overflow:hidden;}
.sw-bar > div {height:100%; border-radius:2px;}
.sw-badge {font-size:.7rem; font-weight:700; padding:2px 8px; border-radius:999px;
           letter-spacing:.04em; white-space:nowrap;}
.sw-section {color:#efefef; font-weight:600; font-size:1rem; margin:6px 0 2px;}
.sw-caption {color:#9c9c9c; font-size:.8rem; margin-bottom:6px;}
div[data-testid="stTabs"] button p {font-size:.95rem;}
</style>
"""


def badge(status: str) -> str:
    color = STATUS.get(status, "#6f6f6f")
    text_color = "#0b0b0b" if status == "WARNING" else "#ffffff"
    return (f'<span class="sw-badge" style="background:{color};color:{text_color}">'
            f'{STATUS_ICON.get(status, "●")} {html.escape(status)}</span>')


def kpi_card(label: str, value: str, detail: str = "", status: str | None = None,
             percent: float | None = None, accent: str = "#338ced") -> str:
    """One metric card. status adds an icon+label badge, percent adds a usage bar."""
    if status:
        accent = STATUS.get(status, accent) if status != "OK" else accent
    bar = ""
    if percent is not None:
        fill = STATUS[status] if status in ("WARNING", "CRITICAL") else accent
        bar = (f'<div class="sw-bar"><div style="width:{min(max(percent, 0), 100):.1f}%;'
               f'background:{fill}"></div></div>')
    return (f'<div class="sw-card" style="--accent:{accent}">'
            f'<div class="label">{html.escape(label)}{badge(status) if status else ""}</div>'
            f'<div class="value">{html.escape(value)}</div>'
            f'<div class="detail">{html.escape(detail)}</div>{bar}</div>')


def header(hostname: str, os_name: str, cpu: str, boot_time: str) -> str:
    return (f'<div class="sw-header"><div><div class="sw-title">System<span>Watch</span></div>'
            f'<div class="sw-sub">Intelligent System Monitoring &amp; Log Analysis Platform</div></div>'
            f'<div class="sw-meta">Host <b>{html.escape(hostname)}</b> · {html.escape(os_name)}<br>'
            f'CPU <b>{html.escape(cpu)}</b> · Booted <b>{html.escape(boot_time)}</b></div></div>')
