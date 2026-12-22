"""Logging helper for Brief-to-Board.

Usage:
    from log_setup import get_logger, log_event
    log = get_logger()
    log_event(log, "command_received", job_id="ab12cd34", user="U123")

Writes readable lines to the console and one JSON object per line to
app.log.jsonl (rotated at ~2 MB, 3 old files kept).
"""
import json
import logging
import sys
from logging.handlers import RotatingFileHandler

LOG_FILE = "app.log.jsonl"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        entry.update(getattr(record, "ctx", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ctx = " ".join(f"{k}={v}" for k, v in getattr(record, "ctx", {}).items())
        line = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.getMessage()} {ctx}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def get_logger(name: str = "brief_bot") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:  # already configured (modules share one logger)
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(ConsoleFormatter())

    logger.addHandler(file_handler)
    logger.addHandler(console)
    return logger


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO,
              exc_info: bool = False, **ctx) -> None:
    """Log one named event with key/value context, e.g. job_id, user, latency_s."""
    logger.log(level, event, exc_info=exc_info, extra={"ctx": ctx})