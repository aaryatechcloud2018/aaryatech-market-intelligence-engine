"""Duplicate prevention and revision tracking.

A record's identity is (source, series, period type, period key). On every run:
  * not stored yet            -> inserted as version 1 ("new")
  * stored and same content   -> only ``last_seen_run`` is updated ("unchanged")
  * stored but content differs -> old version is marked superseded, a new version is
                                 added and the change is logged in ``revisions`` ("revised")
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from public_data_engine.models import content_hash

_INSERT = (
    "INSERT INTO observations (source_id, series_key, period_type, period_key, version_no, is_current, content_hash,"
    " series_label, geography, category, metric, period_start, period_end, value, unit, scalar_factor, currency,"
    " value_in_base_units, evidence_tier, is_sales_evidence, status_code, revision_flag, quality_flags,"
    " release_time, collected_at, source_url, run_id, first_seen_run, last_seen_run, raw_file_id, extra_json)"
    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)


def _values(rec: dict[str, Any], version_no: int, chash: str, run_id: str, raw_id: int | None,
            collected_at: str, first_seen: str) -> tuple:
    return (
        rec["source_id"], rec["series_key"], rec["period_type"], rec["period_key"], version_no, 1, chash,
        rec.get("series_label"), rec.get("geography"), rec.get("category"), rec.get("metric"),
        rec.get("period_start"), rec.get("period_end"), rec.get("value"), rec.get("unit"), rec.get("scalar_factor"),
        rec.get("currency"), rec.get("value_in_base_units"), rec.get("evidence_tier"),
        1 if rec.get("is_sales_evidence") else 0, rec.get("status_code"), rec.get("revision_flag"),
        rec.get("quality_flags"), rec.get("release_time"), collected_at, rec.get("source_url"), run_id,
        first_seen, run_id, raw_id, json.dumps(rec.get("extra") or {}, sort_keys=True, default=str),
    )


def upsert_records(conn: sqlite3.Connection, run_id: str, records: list[dict[str, Any]],
                   raw_id_for: Any = None) -> dict[str, int]:
    """Write records using the rules above. ``raw_id_for(rec)`` returns the raw file id for a record."""
    counts = {"new": 0, "unchanged": 0, "revised": 0}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for rec in records:
        raw_id = raw_id_for(rec) if raw_id_for else rec.get("raw_file_id")
        chash = content_hash(rec)
        cur = conn.execute(
            "SELECT obs_id, version_no, content_hash, value, status_code, release_time, first_seen_run FROM observations"
            " WHERE source_id=? AND series_key=? AND period_type=? AND period_key=? AND is_current=1",
            (rec["source_id"], rec["series_key"], rec["period_type"], rec["period_key"])).fetchone()
        if cur is None:
            conn.execute(_INSERT, _values(rec, 1, chash, run_id, raw_id, now, run_id))
            counts["new"] += 1
        elif cur["content_hash"] == chash:
            conn.execute("UPDATE observations SET last_seen_run=? WHERE obs_id=?", (run_id, cur["obs_id"]))
            counts["unchanged"] += 1
        else:
            new_version = cur["version_no"] + 1
            conn.execute("UPDATE observations SET is_current=0, superseded_run=? WHERE obs_id=?", (run_id, cur["obs_id"]))
            conn.execute(_INSERT, _values(rec, new_version, chash, run_id, raw_id, now, cur["first_seen_run"]))
            conn.execute(
                "INSERT INTO revisions (run_id, source_id, series_key, period_type, period_key, old_version, new_version,"
                " old_value, new_value, old_status, new_status, old_release_time, new_release_time, detected_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, rec["source_id"], rec["series_key"], rec["period_type"], rec["period_key"], cur["version_no"],
                 new_version, cur["value"], rec.get("value"), cur["status_code"], rec.get("status_code"),
                 cur["release_time"], rec.get("release_time"), now))
            counts["revised"] += 1
    conn.commit()
    return counts
