"""Alerting and anomaly detection on live metrics.

Two independent checks run on every sample:
  1. Threshold check  - value >= warning / critical limit (user configurable)
  2. Spike check      - z-score of the newest value against a rolling baseline
A third check, check_targets(), runs on network reachability results.

Raised events are kept in memory, appended to data/events.jsonl and written
to the application log. A cooldown stops the same alert repeating on every refresh.
"""
import json
import statistics
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import config
from utils.logger import get_logger

log = get_logger("alerts")

METRIC_LABELS = {"cpu": "CPU", "ram": "RAM", "disk": "Disk", "swap": "Swap"}
SEVERITY_RANK = {"OK": 0, "WARNING": 1, "CRITICAL": 2}


@dataclass
class MonitoringEvent:
    timestamp: datetime
    metric: str
    severity: str        # WARNING | CRITICAL | INFO
    event_type: str      # threshold | spike | resolved
    value: float
    threshold: float
    message: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = self.timestamp.isoformat(timespec="seconds")
        return d


def classify(value: float, warning: float, critical: float) -> str:
    if value >= critical:
        return "CRITICAL"
    if value >= warning:
        return "WARNING"
    return "OK"


def zscore(history: list[float], latest: float) -> float:
    """How many standard deviations `latest` is above the history mean."""
    if len(history) < 5:
        return 0.0
    mean = statistics.fmean(history)
    # Floor of 1.0 so a perfectly flat baseline does not turn noise into a huge z-score.
    std = max(statistics.pstdev(history), 1.0)
    return (latest - mean) / std


@dataclass
class AnomalyDetector:
    thresholds: dict = field(default_factory=lambda: {k: dict(v) for k, v in config.DEFAULT_THRESHOLDS.items()})
    cooldown_seconds: int = config.ALERT_COOLDOWN_SECONDS
    events_file: object = config.EVENTS_FILE
    persist: bool = True

    def __post_init__(self):
        self.events: deque[MonitoringEvent] = deque(maxlen=500)
        self._last_fired: dict[tuple[str, str], datetime] = {}
        self._state: dict[str, str] = {m: "OK" for m in METRIC_LABELS}
        self._target_down: dict[str, bool] = {}   # reachability target name -> currently down?

    def set_thresholds(self, thresholds: dict):
        for metric, levels in thresholds.items():
            if levels["warning"] > levels["critical"]:
                raise ValueError(f"{metric}: warning threshold must not exceed critical")
        self.thresholds = {k: dict(v) for k, v in thresholds.items()}

    def status(self, values: dict) -> dict:
        """Current OK/WARNING/CRITICAL per metric, for the dashboard indicators."""
        return {m: classify(values[m], t["warning"], t["critical"])
                for m, t in self.thresholds.items() if m in values}

    def _cooled_down(self, key, now: datetime) -> bool:
        last = self._last_fired.get(key)
        return last is None or now - last >= timedelta(seconds=self.cooldown_seconds)

    def _emit(self, event: MonitoringEvent):
        self.events.append(event)
        self._last_fired[(event.metric, event.event_type + event.severity)] = event.timestamp
        level = {"CRITICAL": 50, "WARNING": 30}.get(event.severity, 20)
        log.log(level, "%s alert: %s", METRIC_LABELS.get(event.metric, event.metric), event.message)
        if self.persist:
            try:
                with open(self.events_file, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event.to_dict()) + "\n")
            except OSError as exc:
                log.error("Could not write event file: %s", exc)

    def check(self, values: dict, timestamp: datetime | None = None,
              history: dict | None = None) -> list[MonitoringEvent]:
        """Evaluate one sample.

        values   : {"cpu": 42.0, "ram": 71.5, "disk": 23.0}
        history  : {"cpu": [previous values...]} used for spike detection
        Returns the events raised by this sample.
        """
        now = timestamp or datetime.now()
        history = history or {}
        new: list[MonitoringEvent] = []

        for metric, limits in self.thresholds.items():
            if metric not in values:
                continue
            value = float(values[metric])
            label = METRIC_LABELS.get(metric, metric)
            severity = classify(value, limits["warning"], limits["critical"])
            previous = self._state.get(metric, "OK")

            if severity != "OK":
                key = (metric, "threshold" + severity)
                escalated = SEVERITY_RANK[severity] > SEVERITY_RANK[previous]
                if escalated or self._cooled_down(key, now):
                    limit = limits[severity.lower()]
                    new.append(MonitoringEvent(now, metric, severity, "threshold", round(value, 1), limit,
                                               f"{label} usage {value:.1f}% exceeds {severity.lower()} "
                                               f"threshold {limit:.0f}%"))
            elif previous != "OK":
                new.append(MonitoringEvent(now, metric, "INFO", "resolved", round(value, 1),
                                           limits["warning"],
                                           f"{label} usage back to normal ({value:.1f}%)"))
            self._state[metric] = severity

            # Spike detection: only meaningful while still below the warning threshold.
            past = list(history.get(metric, []))[-config.ANOMALY_WINDOW:]
            z = zscore(past, value)
            if (severity == "OK" and past and z >= config.ANOMALY_Z_SCORE
                    and value - statistics.fmean(past) >= config.ANOMALY_MIN_DELTA
                    and self._cooled_down((metric, "spikeWARNING"), now)):
                new.append(MonitoringEvent(now, metric, "WARNING", "spike", round(value, 1),
                                           round(statistics.fmean(past), 1),
                                           f"Abnormal {label} spike: {value:.1f}% vs baseline "
                                           f"{statistics.fmean(past):.1f}% (z={z:.1f})"))

        for event in new:
            self._emit(event)
        return new

    def check_targets(self, results: list[dict], timestamp: datetime | None = None) -> list[MonitoringEvent]:
        """Evaluate reachability results from network_monitor.check_all().

        results: [{"name": "GitHub", "target": "github.com:443", "reachable": False,
                   "connect_ms": None, "error": "..."}]
        A target that goes down raises CRITICAL (repeated after the cooldown while
        it stays down); a target that comes back raises a RESOLVED event.
        """
        now = timestamp or datetime.now()
        new: list[MonitoringEvent] = []
        for r in results:
            metric = f"service {r['name']}"
            was_down = self._target_down.get(r["name"], False)
            if not r["reachable"]:
                if not was_down or self._cooled_down((metric, "unreachableCRITICAL"), now):
                    new.append(MonitoringEvent(now, metric, "CRITICAL", "unreachable", 0.0, 0.0,
                                               f"{r['name']} ({r['target']}) is unreachable: {r['error']}"))
            elif was_down:
                new.append(MonitoringEvent(now, metric, "INFO", "resolved", r["connect_ms"], 0.0,
                                           f"{r['name']} ({r['target']}) is reachable again "
                                           f"({r['connect_ms']:.0f} ms)"))
            self._target_down[r["name"]] = not r["reachable"]

        for event in new:
            self._emit(event)
        return new

    def recent_events(self, limit: int = 100) -> list[dict]:
        return [e.to_dict() for e in reversed(list(self.events))][:limit]


def load_event_history(path=config.EVENTS_FILE, limit: int = 1000) -> list[dict]:
    """Read persisted events (newest first). Corrupt lines are skipped."""
    events = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        return []
    return list(reversed(events))[:limit]
