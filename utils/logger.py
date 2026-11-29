"""Application logging.

SystemWatch writes its own log in the standard Python logging format,
which the log analyzer can parse. You can upload data/systemwatch.log
to the Log Analyzer and see the app's own events.
"""
import logging
from logging.handlers import RotatingFileHandler

import config

_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(f"systemwatch.{name}")
    root = logging.getLogger("systemwatch")
    if not root.handlers:   # configure once, even though Streamlit reruns the script
        root.setLevel(logging.INFO)
        handler = RotatingFileHandler(config.APP_LOG_FILE, maxBytes=2_000_000,
                                      backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(handler)
    return logger
