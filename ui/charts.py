"""Plotly chart builders. Each function takes plain data and returns a figure,
so app.py contains no chart styling."""
import pandas as pd
import plotly.graph_objects as go

# Each entity keeps one color everywhere (validated dark-mode categorical slots).
SERIES = {
    "cpu": "#338ced",     # blue
    "ram": "#e76624",     # orange
    "sent": "#00a888",    # aqua
    "recv": "#9887ef",    # violet
    "read": "#e24d8b",    # magenta
    "write": "#0aac23",   # green
    "swap": "#b07cc6",    # orchid
}
# Status colors are reserved for state, never used as a series color.
STATUS = {"OK": "#0aac23", "WARNING": "#fbb315", "CRITICAL": "#dc3c3d", "SERIOUS": "#f18a59"}
LEVEL_COLORS = {
    "CRITICAL": STATUS["CRITICAL"],
    "ERROR": STATUS["SERIOUS"],
    "WARNING": STATUS["WARNING"],
    "INFO": "#338ced",
    "DEBUG": "#6f6f6f",
    "UNKNOWN": "#474747",
}
INK = "#efefef"
INK_2 = "#9c9c9c"
GRID = "#303030"
AXIS = "#474747"


def _base(fig: go.Figure, height: int = 300, y_title: str | None = None,
          y_suffix: str = "", y_range=None, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=36 if legend else 12, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="system-ui, -apple-system, 'Segoe UI', sans-serif", color=INK_2, size=12),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                    font=dict(color=INK_2), bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor="#262626", bordercolor=AXIS, font=dict(color=INK)),
        barcornerradius=4,
    )
    fig.update_xaxes(showgrid=False, linecolor=AXIS, tickfont=dict(color=INK_2), zeroline=False)
    fig.update_yaxes(gridcolor=GRID, gridwidth=1, linecolor=AXIS, zeroline=False,
                     tickfont=dict(color=INK_2), title=y_title, ticksuffix=y_suffix, range=y_range)
    return fig


def time_series(df: pd.DataFrame, series: list[tuple[str, str, str]], y_title: str = "",
                y_suffix: str = "", y_range=None, thresholds=None, height: int = 300,
                fill: bool = False) -> go.Figure:
    """series: [(column, label, color)]. thresholds: [(value, label, color)]."""
    fig = go.Figure()
    for col, label, color in series:
        fig.add_trace(go.Scatter(
            x=df["timestamp"], y=df[col], name=label, mode="lines",
            line=dict(color=color, width=2),
            fill="tozeroy" if fill else None,
            fillcolor=_alpha(color, 0.12) if fill else None,
            hovertemplate=f"{label}: %{{y:.1f}}{y_suffix}<extra></extra>",
        ))
    for value, label, color in thresholds or []:
        fig.add_hline(y=value, line=dict(color=color, width=1, dash="dash"),
                      annotation_text=label, annotation_position="top left",
                      annotation_font=dict(color=INK_2, size=11))
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(tickformat="%H:%M:%S")
    return _base(fig, height, y_title, y_suffix, y_range)


def per_core_bars(values: list[float], height: int = 240) -> go.Figure:
    labels = [f"Core {i}" for i in range(len(values))]
    fig = go.Figure(go.Bar(
        x=labels, y=values, marker_color=SERIES["cpu"],
        hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
    ))
    fig.update_layout(bargap=0.35)
    return _base(fig, height, None, "%", [0, 100], legend=False)


def disk_bars(disks: list[dict], height: int = 220) -> go.Figure:
    names = [d["mountpoint"] for d in disks]
    used = [d["used"] / 1024**3 for d in disks]
    free = [d["free"] / 1024**3 for d in disks]
    fig = go.Figure()
    fig.add_trace(go.Bar(y=names, x=used, name="Used", orientation="h",
                         marker=dict(color=SERIES["cpu"], line=dict(color="#191919", width=2)),
                         hovertemplate="%{y} used: %{x:.1f} GB<extra></extra>"))
    fig.add_trace(go.Bar(y=names, x=free, name="Free", orientation="h",
                         marker=dict(color="#383838", line=dict(color="#191919", width=2)),
                         hovertemplate="%{y} free: %{x:.1f} GB<extra></extra>"))
    fig.update_layout(barmode="stack", bargap=0.45)
    fig = _base(fig, height, None, " GB")
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", ticksuffix="", autorange="reversed")
    fig.update_xaxes(showgrid=True, gridcolor=GRID, ticksuffix=" GB")
    return fig


def horizontal_bars(labels, values, color: str, suffix: str = "", height: int = 320) -> go.Figure:
    fig = go.Figure(go.Bar(
        y=labels, x=values, orientation="h", marker_color=color,
        hovertemplate=f"%{{y}}: %{{x:.1f}}{suffix}<extra></extra>",
    ))
    fig.update_layout(bargap=0.35)
    fig = _base(fig, height, None, legend=False)
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    fig.update_xaxes(showgrid=True, gridcolor=GRID, ticksuffix=suffix)
    return fig


def log_timeline(tl: pd.DataFrame, height: int = 300) -> go.Figure:
    fig = go.Figure()
    for level in ["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "UNKNOWN"]:
        sub = tl[tl["level"] == level]
        if sub.empty:
            continue
        fig.add_trace(go.Bar(
            x=sub["timestamp"], y=sub["count"], name=level,
            marker=dict(color=LEVEL_COLORS[level], line=dict(color="#191919", width=1)),
            hovertemplate=f"{level}: %{{y}}<extra></extra>",
        ))
    fig.update_layout(barmode="stack", hovermode="x unified", bargap=0.15)
    return _base(fig, height, "Entries")


def category_bars(cc: pd.DataFrame, height: int = 300) -> go.Figure:
    """Stacked horizontal bars: problem category x level."""
    order = cc.groupby("category")["count"].sum().sort_values(ascending=False).index.tolist()
    fig = go.Figure()
    for level in ["CRITICAL", "ERROR", "WARNING"]:
        sub = cc[cc["level"] == level].set_index("category").reindex(order).fillna(0)
        if sub["count"].sum() == 0:
            continue
        fig.add_trace(go.Bar(
            y=order, x=sub["count"], name=level, orientation="h",
            marker=dict(color=LEVEL_COLORS[level], line=dict(color="#191919", width=2)),
            hovertemplate=f"%{{y}} {level}: %{{x}}<extra></extra>",
        ))
    fig.update_layout(barmode="stack", bargap=0.35)
    fig = _base(fig, height)
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    fig.update_xaxes(showgrid=True, gridcolor=GRID, dtick=1 if cc["count"].max() < 10 else None)
    return fig


def _alpha(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"
