"""SQLite metadata store: runs, raw files, versioned observations, checks, events.

Raw files are stored on disk (see rawstore.py); the database only holds their
paths and fingerprints.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_registry (
    source_id TEXT PRIMARY KEY,
    name TEXT, publisher TEXT, url TEXT, access_method TEXT,
    licence_note TEXT, evidence_tier TEXT, is_sales_evidence INTEGER,
    status_note TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT, finished_at TEXT, status TEXT,
    config_hash TEXT, config_json TEXT, config_path TEXT,
    engine_version TEXT, python_version TEXT, pandas_version TEXT, sources_requested TEXT
);
CREATE TABLE IF NOT EXISTS connector_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, source_id TEXT, started_at TEXT, finished_at TEXT, status TEXT,
    rows_read INTEGER DEFAULT 0, rows_new INTEGER DEFAULT 0, rows_unchanged INTEGER DEFAULT 0,
    rows_revised INTEGER DEFAULT 0, rows_rejected INTEGER DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS raw_files (
    raw_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, source_id TEXT, name TEXT, source_url TEXT, collected_at TEXT,
    path TEXT, sha256 TEXT, bytes INTEGER, http_status INTEGER, content_type TEXT,
    reporting_period TEXT, duplicate_of INTEGER, notes TEXT
);
CREATE INDEX IF NOT EXISTS ix_raw_sha ON raw_files (source_id, name, sha256);
CREATE TABLE IF NOT EXISTS observations (
    obs_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL, series_key TEXT NOT NULL, period_type TEXT NOT NULL,
    period_key TEXT NOT NULL, version_no INTEGER NOT NULL, is_current INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    series_label TEXT, geography TEXT, category TEXT, metric TEXT,
    period_start TEXT, period_end TEXT, value REAL, unit TEXT, scalar_factor REAL,
    currency TEXT, value_in_base_units REAL,
    evidence_tier TEXT, is_sales_evidence INTEGER,
    status_code TEXT, revision_flag TEXT, quality_flags TEXT,
    release_time TEXT, collected_at TEXT, source_url TEXT,
    run_id TEXT, first_seen_run TEXT, last_seen_run TEXT, superseded_run TEXT,
    raw_file_id INTEGER, extra_json TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_obs_version
    ON observations (source_id, series_key, period_type, period_key, version_no);
CREATE INDEX IF NOT EXISTS ix_obs_current
    ON observations (source_id, series_key, period_type, period_key, is_current);
CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, source_id TEXT, series_key TEXT, period_type TEXT, period_key TEXT,
    old_version INTEGER, new_version INTEGER, old_value REAL, new_value REAL,
    old_status TEXT, new_status TEXT, old_release_time TEXT, new_release_time TEXT, detected_at TEXT
);
CREATE TABLE IF NOT EXISTS rejected_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, source_id TEXT, reason TEXT, record_json TEXT, raw_file_id INTEGER
);
CREATE TABLE IF NOT EXISTS quality_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, source_id TEXT, check_name TEXT, severity TEXT, status TEXT,
    detail TEXT, n_affected INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, ts TEXT, level TEXT, source_id TEXT, message TEXT
);
"""


def connect(db_file: Path | str) -> sqlite3.Connection:
    Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn
