import io
import json
from datetime import datetime

import pandas as pd

import config
from analyzer import log_parser as lp
from utils import data_export as dx


def history():
    return pd.DataFrame({
        "timestamp": pd.date_range("2026-11-29 10:00", periods=4, freq="2s"),
        "cpu_percent": [10.0, 20.0, 30.0, 40.0],
        "ram_percent": [50.0, 50.0, 60.0, 60.0],
    })


def test_metrics_csv_round_trip():
    data, path = dx.export_metrics(history(), save=False)
    assert path is None
    assert data.startswith(b"\xef\xbb\xbf")            # BOM for Excel
    back = pd.read_csv(io.BytesIO(data), encoding="utf-8-sig")
    assert back["cpu_percent"].tolist() == [10.0, 20.0, 30.0, 40.0]


def test_save_writes_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "EXPORT_DIR", tmp_path)
    _, path = dx.export_metrics(history(), save=True)
    assert path.exists() and path.parent == tmp_path


def test_summary_statistics():
    s = dx.metrics_summary(history()).set_index("metric")
    assert s.loc["cpu_percent", "mean"] == 25.0
    assert s.loc["cpu_percent", "max"] == 40.0
    assert s.loc["cpu_percent", "last"] == 40.0


def test_events_csv_has_header_when_empty():
    data, _ = dx.export_events([], save=False)
    assert data.decode("utf-8-sig").startswith("timestamp,metric,severity")


def test_log_report_json_is_serializable():
    df = lp.parse_text("2026-11-28 08:00:00,000 ERROR [db] Database down\n")
    report = dx.build_log_report("x.log", lp.summarize(df), lp.top_errors(df), lp.category_counts(df))
    data, _ = dx.export_log_report_json(report, save=False)
    parsed = json.loads(data)
    assert parsed["summary"]["level_counts"]["ERROR"] == 1
    assert parsed["top_errors"][0]["category"] == "Database"
    datetime.fromisoformat(parsed["generated_at"])
