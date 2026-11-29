"""CSV / JSON export for metrics, events and log analysis results.

Each function returns bytes (for a browser download) and optionally saves
a timestamped copy under data/exports/.
"""
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

import config
from utils.logger import get_logger

log = get_logger("export")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _save(data: bytes, prefix: str, ext: str, save: bool) -> Path | None:
    if not save:
        return None
    path = config.EXPORT_DIR / f"{prefix}_{_stamp()}.{ext}"
    try:
        path.write_bytes(data)
        log.info("Exported %s (%d bytes)", path.name, len(data))
        return path
    except OSError as exc:
        log.error("Export to %s failed: %s", path, exc)
        return None


def _json_default(obj):
    if isinstance(obj, (datetime, pd.Timestamp)):
        return obj.isoformat()
    if pd.isna(obj):
        return None
    return str(obj)


def dataframe_to_csv(df: pd.DataFrame, prefix: str, save: bool = True) -> tuple[bytes, Path | None]:
    # utf-8-sig adds a BOM so Excel on Windows opens the file with the correct encoding.
    data = df.to_csv(index=False).encode("utf-8-sig")
    return data, _save(data, prefix, "csv", save)


def export_metrics(history: pd.DataFrame, save: bool = True):
    return dataframe_to_csv(history, "metrics", save)


def export_events(events: list[dict], save: bool = True):
    cols = ["timestamp", "metric", "severity", "event_type", "value", "threshold", "message"]
    return dataframe_to_csv(pd.DataFrame(events, columns=cols), "events", save)


def export_log_entries(entries: pd.DataFrame, save: bool = True):
    return dataframe_to_csv(entries, "log_entries", save)


def build_log_report(source_name: str, summary: dict, top_errors: pd.DataFrame,
                     categories: pd.DataFrame) -> dict:
    return {
        "report": "SystemWatch Log Analysis",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_file": source_name,
        "summary": summary,
        "top_errors": top_errors.to_dict(orient="records"),
        "categories": categories.to_dict(orient="records"),
    }


def export_log_report_json(report: dict, save: bool = True):
    data = json.dumps(report, indent=2, default=_json_default).encode("utf-8")
    return data, _save(data, "log_report", "json", save)


def metrics_summary(history: pd.DataFrame) -> pd.DataFrame:
    """min / mean / max / p95 per numeric metric column."""
    numeric = history.select_dtypes("number")
    if numeric.empty:
        return pd.DataFrame()
    stats = pd.DataFrame({
        "min": numeric.min(),
        "mean": numeric.mean(),
        "p95": numeric.quantile(0.95),
        "max": numeric.max(),
        "last": numeric.iloc[-1],
    }).round(2)
    stats.index.name = "metric"
    return stats.reset_index()
