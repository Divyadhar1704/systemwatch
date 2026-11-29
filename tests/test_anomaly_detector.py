import json
from datetime import datetime, timedelta

import pytest

from analyzer.anomaly_detector import AnomalyDetector, classify, load_event_history, zscore

T0 = datetime(2026, 11, 29, 10, 0, 0)
OK = {"cpu": 10, "ram": 50, "disk": 30}


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def detector(**kw):
    return AnomalyDetector(persist=False, **kw)


def test_classify():
    assert classify(50, 75, 90) == "OK"
    assert classify(75, 75, 90) == "WARNING"
    assert classify(95, 75, 90) == "CRITICAL"


def test_threshold_events():
    d = detector()
    events = d.check({"cpu": 80, "ram": 95, "disk": 30}, at(0))
    assert {(e.metric, e.severity) for e in events} == {("cpu", "WARNING"), ("ram", "CRITICAL")}


def test_swap_threshold_alert():
    d = detector()
    events = d.check({**OK, "swap": 85}, at(0))                    # default critical is 80
    assert [(e.metric, e.severity) for e in events] == [("swap", "CRITICAL")]
    assert events[0].message.startswith("Swap usage 85.0%")
    resolved = d.check({**OK, "swap": 10}, at(2))
    assert [(e.metric, e.event_type) for e in resolved] == [("swap", "resolved")]


def test_missing_metric_is_skipped():
    # OK has no "swap" key: the detector must skip it, not crash.
    assert detector().check(OK, at(0)) == []
    assert "swap" not in detector().status(OK)


def test_cooldown_suppresses_repeats_but_not_escalation():
    d = detector(cooldown_seconds=60)
    assert len(d.check({**OK, "cpu": 80}, at(0))) == 1
    assert d.check({**OK, "cpu": 81}, at(5)) == []                 # same alert, in cooldown
    escalated = d.check({**OK, "cpu": 95}, at(10))
    assert [e.severity for e in escalated] == ["CRITICAL"]          # escalation is immediate
    assert len(d.check({**OK, "cpu": 95}, at(80))) == 1             # after cooldown it repeats


def test_resolved_event():
    d = detector()
    d.check({**OK, "cpu": 80}, at(0))
    events = d.check(OK, at(2))
    assert [(e.event_type, e.severity) for e in events] == [("resolved", "INFO")]


def test_spike_detection():
    d = detector()
    baseline = {"cpu": [10, 11, 9, 10, 12, 11, 10, 9, 10, 11]}
    events = d.check({**OK, "cpu": 55}, at(0), baseline)
    assert [e.event_type for e in events] == ["spike"]
    # small change on the same baseline is not a spike
    assert detector().check({**OK, "cpu": 14}, at(0), baseline) == []


def test_zscore_needs_history():
    assert zscore([10, 10], 90) == 0.0


def test_invalid_thresholds_rejected():
    with pytest.raises(ValueError):
        detector().set_thresholds({"cpu": {"warning": 95, "critical": 90}})


def target(reachable, connect_ms=None):
    return {"name": "GitHub", "target": "github.com:443", "reachable": reachable,
            "connect_ms": connect_ms, "error": "" if reachable else "timeout"}


def test_target_down_cooldown_and_recovery():
    d = detector(cooldown_seconds=60)
    assert d.check_targets([target(True, 20.0)], at(0)) == []          # healthy: no event
    down = d.check_targets([target(False)], at(30))
    assert [(e.severity, e.event_type) for e in down] == [("CRITICAL", "unreachable")]
    assert d.check_targets([target(False)], at(60)) == []              # still down, in cooldown
    assert len(d.check_targets([target(False)], at(100))) == 1         # reminder after cooldown
    back = d.check_targets([target(True, 25.0)], at(130))
    assert [(e.severity, e.event_type) for e in back] == [("INFO", "resolved")]


def test_events_are_persisted(tmp_path):
    path = tmp_path / "events.jsonl"
    d = AnomalyDetector(events_file=path, persist=True)
    d.check({**OK, "cpu": 99}, at(0))
    with path.open("a") as fh:
        fh.write("not json\n")                   # corrupt line must be skipped
    history = load_event_history(path)
    assert len(history) == 1 and history[0]["severity"] == "CRITICAL"
    assert json.loads(path.read_text().splitlines()[0])["metric"] == "cpu"
