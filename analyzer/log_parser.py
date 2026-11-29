"""Log file parser and analyzer.

Supported formats (detected per line, so mixed files also work):
  * Python / Java style   2026-11-28 08:21:37,902 ERROR [db] message
  * ISO-8601              2026-11-28T12:02:40Z [ERROR] message
  * Syslog                Nov 28 14:10:12 host process[pid]: ERROR message
  * Apache error style    [28/Nov/2026:14:10:12 +0000] [error] message

Pipeline:  raw text -> lines -> LogEntry dicts -> pandas DataFrame -> summary
"""
import re
from datetime import datetime

import pandas as pd

import config

# ------------------------------------------------------------- timestamps
_ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)(Z|[+-]\d{2}:?\d{2})?")
_SYSLOG_RE = re.compile(r"^([A-Z][a-z]{2}\s+\d{1,2}\s\d{2}:\d{2}:\d{2})")
_APACHE_RE = re.compile(r"\[(\d{2}/[A-Z][a-z]{2}/\d{4}:\d{2}:\d{2}:\d{2})(?:\s[+-]\d{4})?\]")

# ----------------------------------------------------------------- levels
_LEVEL_WORDS = "|".join(sorted(config.LEVEL_ALIASES, key=len, reverse=True))
_LEVEL_RE = re.compile(rf"\b({_LEVEL_WORDS})\b")                       # uppercase, anywhere
_LEVEL_BRACKET_RE = re.compile(rf"\[({_LEVEL_WORDS})\]", re.IGNORECASE)  # [error] style

# ----------------------------------------------------------------- source
_SYSLOG_SOURCE_RE = re.compile(r"^\s*\S+\s+([\w.\-/]+?)(?:\[\d+\])?:\s")
_BRACKET_RE = re.compile(r"\[([^\]]{1,40})\]")
_PREFIX_SOURCE_RE = re.compile(r"^\s*([\w.\-]{2,30}):\s")

# -------------------------------------------------- signature normalizing
_NORMALIZERS = [
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<UUID>"),
    (re.compile(r"\b0x[0-9a-f]+\b", re.I), "<HEX>"),
    # numbers not glued to a preceding letter: keeps eth0 / sda2 / v1, replaces 8123456kB
    (re.compile(r"(?<![A-Za-z<])\d+(?:\.\d+)?"), "<N>"),
    (re.compile(r"\s+"), " "),
]

# Keyword rules compiled once. (?<![a-z0-9]) stops "port" matching "report".
_CATEGORY_RULES = [
    (cat, re.compile("|".join(rf"(?<![a-z0-9]){re.escape(k)}" for k in kws)))
    for cat, kws in config.ERROR_CATEGORIES.items()
]

COLUMNS = ["line_no", "timestamp", "level", "source", "category",
           "message", "details", "signature"]


def parse_timestamp(line: str, default_year: int | None = None):
    """Return (datetime or None, end index of the matched timestamp)."""
    m = _ISO_RE.match(line)
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace(",", ".").replace(" ", "T")), m.end()
        except ValueError:
            pass
    m = _SYSLOG_RE.match(line)
    if m:
        year = default_year or datetime.now().year     # syslog lines have no year
        try:
            text = re.sub(r"\s+", " ", m.group(1))
            return datetime.strptime(f"{year} {text}", "%Y %b %d %H:%M:%S"), m.end()
        except ValueError:
            pass
    m = _APACHE_RE.search(line)
    if m:
        try:
            return datetime.strptime(m.group(1), "%d/%b/%Y:%H:%M:%S"), m.end()
        except ValueError:
            pass
    return None, 0


def parse_level(text: str):
    """Return (canonical level or None, match end index)."""
    m = _LEVEL_RE.search(text) or _LEVEL_BRACKET_RE.search(text)
    if not m:
        return None, 0
    return config.LEVEL_ALIASES[m.group(1).upper()], m.end()


def extract_source(rest: str, level_start: int | None) -> str:
    """Best-effort component name: [module], process[pid]:, or 'name:'."""
    head = rest[:level_start] if level_start else rest
    m = _SYSLOG_SOURCE_RE.match(head)
    if m:
        return m.group(1)
    for b in _BRACKET_RE.findall(rest):
        if b.upper() not in config.LEVEL_ALIASES:
            return b.strip()
    return ""


def categorize(message: str) -> str:
    text = message.lower()
    for category, pattern in _CATEGORY_RULES:
        if pattern.search(text):
            return category
    return config.DEFAULT_CATEGORY


def make_signature(message: str) -> str:
    sig = message
    for pattern, repl in _NORMALIZERS:
        sig = pattern.sub(repl, sig)
    return sig.strip()[:200]


def _clean_message(text: str) -> str:
    text = re.sub(r"^\s*\[[^\]]{1,40}\]", "", text)   # drop a leading [module]
    return text.strip(" :-]|\t")


def parse_line(line: str, line_no: int, default_year: int | None = None) -> dict | None:
    """Parse one line. Returns None when the line has no timestamp and
    no level (it is then treated as a continuation of the previous entry)."""
    ts, ts_end = parse_timestamp(line, default_year)
    rest = line[ts_end:]
    level, lvl_end = parse_level(rest)
    if ts is None and level is None:
        return None

    lvl_match = (_LEVEL_RE.search(rest) or _LEVEL_BRACKET_RE.search(rest)) if level else None
    source = extract_source(rest, lvl_match.start() if lvl_match else None)
    message = _clean_message(rest[lvl_end:] if level else rest)

    if not source:   # "nginx-proxy: connect() failed" -> source nginx-proxy
        m = _PREFIX_SOURCE_RE.match(message)
        if m:
            source = m.group(1)
            message = message[m.end():].strip()

    return {
        "line_no": line_no,
        "timestamp": ts,
        "level": level or "UNKNOWN",
        "source": source,
        "category": categorize(message),
        "message": message,
        "details": "",
        "signature": make_signature(message),
    }


def decode_bytes(raw: bytes) -> str:
    """Decode uploaded bytes. Windows tools often write UTF-16 with a BOM."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def parse_text(text: str, default_year: int | None = None) -> pd.DataFrame:
    entries: list[dict] = []
    for i, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip()
        if not line.strip():
            continue
        entry = parse_line(line, i, default_year)
        if entry is not None:
            entries.append(entry)
        elif entries:
            # continuation line (stack trace etc.)
            prev = entries[-1]
            prev["details"] = f"{prev['details']}\n{line}" if prev["details"] else line
        else:
            entries.append({"line_no": i, "timestamp": None, "level": "UNKNOWN", "source": "",
                            "category": config.DEFAULT_CATEGORY, "message": line.strip(),
                            "details": "", "signature": make_signature(line.strip())})

    df = pd.DataFrame(entries, columns=COLUMNS)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    # Informational lines are not "errors", so only problem levels keep a category.
    df.loc[~df["level"].isin(["CRITICAL", "ERROR", "WARNING"]), "category"] = "-"
    return df


def parse_file(path, default_year: int | None = None) -> pd.DataFrame:
    with open(path, "rb") as fh:
        return parse_text(decode_bytes(fh.read()), default_year)


# ------------------------------------------------------------------ analysis
PROBLEM_LEVELS = ["CRITICAL", "ERROR", "WARNING"]


def level_counts(df: pd.DataFrame) -> dict:
    counts = df["level"].value_counts()
    return {lvl: int(counts.get(lvl, 0)) for lvl in config.LEVEL_ORDER if counts.get(lvl, 0) or
            lvl in ("CRITICAL", "ERROR", "WARNING", "INFO")}


def top_errors(df: pd.DataFrame, n: int = 10, levels=("CRITICAL", "ERROR")) -> pd.DataFrame:
    """Most frequent problem signatures with first/last occurrence."""
    sub = df[df["level"].isin(levels)]
    if sub.empty:
        return pd.DataFrame(columns=["signature", "level", "category", "count",
                                     "first_seen", "last_seen", "example"])
    grouped = (sub.groupby("signature")
                  .agg(level=("level", "first"), category=("category", "first"),
                       count=("signature", "size"), first_seen=("timestamp", "min"),
                       last_seen=("timestamp", "max"), example=("message", "first"))
                  .reset_index()
                  .sort_values(["count", "first_seen"], ascending=[False, True]))
    return grouped.head(n).reset_index(drop=True)


def category_counts(df: pd.DataFrame, levels=PROBLEM_LEVELS) -> pd.DataFrame:
    sub = df[df["level"].isin(levels)]
    return (sub.groupby(["category", "level"]).size()
               .reset_index(name="count").sort_values("count", ascending=False))


def pick_bucket(df: pd.DataFrame) -> str:
    ts = df["timestamp"].dropna()
    if ts.empty:
        return "1h"
    span = (ts.max() - ts.min()).total_seconds()
    for freq, seconds in (("1min", 3600), ("5min", 6 * 3600), ("15min", 24 * 3600),
                          ("1h", 7 * 86400)):
        if span <= seconds:
            return freq
    return "1D"


def timeline(df: pd.DataFrame, freq: str | None = None) -> pd.DataFrame:
    """Entry counts per time bucket and level (for the stacked chart)."""
    sub = df.dropna(subset=["timestamp"])
    if sub.empty:
        return pd.DataFrame(columns=["timestamp", "level", "count"])
    freq = freq or pick_bucket(sub)
    return (sub.groupby([pd.Grouper(key="timestamp", freq=freq), "level"])
               .size().reset_index(name="count"))


def summarize(df: pd.DataFrame) -> dict:
    ts = df["timestamp"].dropna()
    counts = level_counts(df)
    total = len(df)
    problems = counts.get("CRITICAL", 0) + counts.get("ERROR", 0)
    errs = top_errors(df, n=1)
    return {
        "total_entries": total,
        "level_counts": counts,
        "error_rate_percent": round(100 * problems / total, 1) if total else 0.0,
        "start": ts.min() if not ts.empty else None,
        "end": ts.max() if not ts.empty else None,
        "unique_error_signatures": int(df[df["level"].isin(["CRITICAL", "ERROR"])]["signature"].nunique()),
        "most_common_error": errs.iloc[0]["example"] if not errs.empty else None,
        "most_common_error_count": int(errs.iloc[0]["count"]) if not errs.empty else 0,
        "unparsed_timestamps": int(df["timestamp"].isna().sum()),
    }
