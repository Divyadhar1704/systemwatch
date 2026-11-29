from datetime import datetime

import config
from analyzer import log_parser as lp

SAMPLE = """\
2026-11-28 08:21:37,902 ERROR [db] Database connection failed: could not connect to server 10.0.2.15:5432
2026-11-28 08:21:40,915 ERROR [db] Database connection failed: could not connect to server 10.0.2.16:5432
2026-11-28 08:30:11,330 WARNING [auth] Failed login attempt for user root from 203.0.113.45
2026-11-28 08:44:09,560 ERROR [api] Unhandled exception while processing order 88213
Traceback (most recent call last):
  File "service.py", line 142, in create_order
TypeError: unsupported operand
2026-11-28T12:45:10Z [FATAL] nginx-proxy: worker process 4 exited on signal 11 (core dumped)
Nov 28 14:10:12 srv-app01 kernel: ERROR Out of memory: Killed process 5521 (java)
2026-11-28 09:00:00,000 INFO [main] Health check OK
"""


def parse():
    return lp.parse_text(SAMPLE, default_year=2026)


def test_entry_count_and_continuation_lines():
    df = parse()
    assert len(df) == 7                          # 3 traceback lines merged into their error
    tb = df[df["line_no"] == 4].iloc[0]
    assert "TypeError" in tb["details"]


def test_levels_and_aliases():
    df = parse()
    assert df["level"].tolist() == ["ERROR", "ERROR", "WARNING", "ERROR", "CRITICAL", "ERROR", "INFO"]


def test_timestamp_formats():
    df = parse()
    assert df.iloc[0]["timestamp"] == datetime(2026, 11, 28, 8, 21, 37, 902000)
    assert df.iloc[4]["timestamp"] == datetime(2026, 11, 28, 12, 45, 10)      # ISO with Z
    assert df.iloc[5]["timestamp"] == datetime(2026, 11, 28, 14, 10, 12)      # syslog
    assert df["timestamp"].notna().all()


def test_sources():
    df = parse()
    assert df.iloc[0]["source"] == "db"
    assert df.iloc[4]["source"] == "nginx-proxy"
    assert df.iloc[5]["source"] == "kernel"


def test_categories():
    df = parse()
    cats = dict(zip(df["line_no"], df["category"]))
    assert cats[1] == "Database"
    assert cats[3] == "Auth / Security"
    assert cats[8] == "Service"
    assert cats[9] == "Memory"
    assert cats[10] == "-"                       # INFO lines are not problems


def test_signature_groups_variable_parts():
    a = lp.make_signature("could not connect to server 10.0.2.15:5432")
    b = lp.make_signature("could not connect to server 10.0.2.16:5432")
    assert a == b == "could not connect to server <IP>"
    assert lp.make_signature("eth0 link down") == "eth0 link down"    # device names kept


def test_top_errors_and_summary():
    df = parse()
    top = lp.top_errors(df)
    assert top.iloc[0]["count"] == 2
    assert top.iloc[0]["category"] == "Database"
    s = lp.summarize(df)
    assert s["total_entries"] == 7
    assert s["level_counts"]["CRITICAL"] == 1
    assert s["most_common_error_count"] == 2


def test_lines_without_structure():
    df = lp.parse_text("just some text\nanother line")
    assert len(df) == 1 and df.iloc[0]["level"] == "UNKNOWN"


def test_empty_input():
    df = lp.parse_text("")
    assert df.empty
    assert lp.top_errors(df).empty
    assert lp.timeline(df).empty


def test_decode_utf16_and_latin1():
    assert lp.decode_bytes("ERROR x".encode("utf-16")) == "ERROR x"
    assert lp.decode_bytes("caf\xe9 ERROR".encode("latin-1")) == "caf\xe9 ERROR"


def test_all_sample_logs_parse_fully():
    for path in config.SAMPLE_LOG_DIR.glob("*.log"):
        df = lp.parse_file(path, default_year=2026)
        assert not df.empty, path.name
        assert df["timestamp"].notna().all(), path.name
        assert (df["level"] != "UNKNOWN").all(), path.name
