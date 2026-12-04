"""Logging for the extraction engine.

Same console + file approach as ``src/utils/logging_config.py`` in this
repository, plus a handler that copies every message into the database
(``run_events``) so the execution log can be exported with the data.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

LOGGER_NAME = "public_data_engine"
_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class DBHandler(logging.Handler):
    def __init__(self, conn: sqlite3.Connection, run_id: str):
        super().__init__()
        self.conn, self.run_id = conn, run_id

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - thin wrapper
        try:
            source = getattr(record, "source_id", None)
            self.conn.execute(
                "INSERT INTO run_events (run_id, ts, level, source_id, message) VALUES (?,?,?,?,?)",
                (self.run_id, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 record.levelname, source, record.getMessage()),
            )
            self.conn.commit()
        except Exception:
            pass


def setup_logging(log_dir: Path, conn: sqlite3.Connection, run_id: str, level: str = "INFO") -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    fmt = logging.Formatter(_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    file_h = logging.FileHandler(log_dir / "engine.log", encoding="utf-8")
    file_h.setFormatter(fmt)
    logger.addHandler(console)
    logger.addHandler(file_h)
    logger.addHandler(DBHandler(conn, run_id))
    logger.propagate = False
    return logger


def get_logger(source_id: str | None = None) -> logging.LoggerAdapter:
    return logging.LoggerAdapter(logging.getLogger(LOGGER_NAME), {"source_id": source_id})
