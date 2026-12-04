"""Run orchestration: one run, several isolated connectors, then exports and the quality report."""

from __future__ import annotations

import platform
import sqlite3
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from public_data_engine import __version__
from public_data_engine.connectors import CONNECTORS
from public_data_engine.connectors.base import Context
from public_data_engine.db import connect
from public_data_engine.exports import export_clean, export_metadata, export_unified
from public_data_engine.http_client import HttpClient
from public_data_engine.logging_setup import get_logger, setup_logging
from public_data_engine.quality_report import build_report, verdict
from public_data_engine.rawstore import RawStore
from public_data_engine.registry import register_sources
from public_data_engine.settings import ConfigError, Paths, Settings, default_data_root, validate_settings
from public_data_engine.versioning import upsert_records


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run_extraction(settings: Settings, only: list[str] | None = None, data_root: Path | None = None,
                   session: Any = None, excel: bool = False, run_id: str | None = None) -> dict[str, Any]:
    """Run the engine once. Returns a summary dict (also written to the reports folder)."""
    problems = validate_settings(settings)
    if problems:
        raise ConfigError("Settings problems:\n- " + "\n- ".join(problems))
    paths = Paths(Path(data_root) if data_root else default_data_root())
    paths.make_all()
    conn = connect(paths.db_file)
    run_id = run_id or new_run_id()
    setup_logging(paths.logs, conn, run_id, settings.data.get("logging", {}).get("level", "INFO"))
    log = get_logger()
    register_sources(conn)

    wanted = [s for s in settings.enabled_sources() if not only or s in only]
    unknown = [s for s in (only or []) if s not in CONNECTORS]
    if unknown:
        raise ConfigError(f"Unknown source(s) in --only: {', '.join(unknown)}. Known: {', '.join(CONNECTORS)}")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO runs (run_id, started_at, status, config_hash, config_json, config_path, engine_version,"
        " python_version, pandas_version, sources_requested) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (run_id, started, "running", settings.config_hash, settings.config_json, str(settings.source_path),
         __version__, platform.python_version(), pd.__version__, ",".join(wanted)))
    conn.commit()
    log.info(f"Run {run_id} started. Sources: {', '.join(wanted) or 'none'}. Data folder: {paths.root}")

    http = HttpClient(settings.data.get("http", {}), session=session)
    ctx = Context(settings=settings, paths=paths, conn=conn, run_id=run_id, http=http,
                  rawstore=RawStore(paths.raw, conn, run_id))
    summary: dict[str, Any] = {"run_id": run_id, "sources": {}}
    for sid in wanted:
        summary["sources"][sid] = _run_one(sid, ctx, conn, run_id)

    statuses = [v["status"] for v in summary["sources"].values()]
    any_warn = conn.execute("SELECT 1 FROM quality_checks WHERE run_id=? AND status='warn' LIMIT 1", (run_id,)).fetchone()
    summary["verdict"] = verdict(statuses, bool(any_warn))
    final = {"PASSED": "ok", "PASSED WITH WARNINGS": "ok_with_warnings", "FAILED": "failed"}[summary["verdict"]]
    conn.execute("UPDATE runs SET finished_at=?, status=? WHERE run_id=?",
                 (datetime.now(timezone.utc).isoformat(timespec="seconds"), final, run_id))
    conn.commit()
    try:
        summary["files"] = [str(p) for p in export_clean(conn, paths) + export_unified(conn, paths, run_id, excel)
                            + export_metadata(conn, paths, run_id)]
        summary["quality_report"] = str(build_report(conn, run_id, paths))
    except Exception as exc:  # exports must not hide the extraction result
        log.error(f"Writing outputs failed: {exc}")
        summary["export_error"] = str(exc)
        summary["verdict"] = "FAILED"
    log.info(f"Run {run_id} finished: {summary['verdict']}")
    summary["paths"] = paths
    conn.close()
    return summary


def _run_one(sid: str, ctx: Context, conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    log = get_logger(sid)
    t0 = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cur = conn.execute("INSERT INTO connector_runs (run_id, source_id, started_at, status) VALUES (?,?,?,?)",
                       (run_id, sid, t0, "running"))
    cid = cur.lastrowid
    res: dict[str, Any] = {"status": "failed", "read": 0, "new": 0, "unchanged": 0, "revised": 0, "rejected": 0,
                           "error": None, "checks": []}
    try:
        out = CONNECTORS[sid](ctx).extract()
        res["read"], res["rejected"] = out.rows_read, len(out.rejected)
        for c in out.checks:
            status = "pass" if c.passed else ("fail" if c.severity == "fail" else ("warn" if c.severity == "warn" else "info"))
            conn.execute("INSERT INTO quality_checks (run_id, source_id, check_name, severity, status, detail, n_affected)"
                         " VALUES (?,?,?,?,?,?,?)", (run_id, sid, c.name, c.severity, status, c.detail, c.n_affected))
            res["checks"].append((c.name, status))
        for reason, rec in out.rejected:
            import json
            conn.execute("INSERT INTO rejected_records (run_id, source_id, reason, record_json) VALUES (?,?,?,?)",
                         (run_id, sid, reason, json.dumps(rec, default=str)))
        conn.commit()
        blocking = out.blocking_failures()
        if blocking:
            res["status"] = "validation_failed"
            res["error"] = "; ".join(f"{b.name}: {b.detail}" for b in blocking)
            log.error(f"Validation failed, nothing written for {sid}: {res['error']}")
        else:
            counts = upsert_records(conn, run_id, out.records)
            res.update(counts)
            warned = any(s == "warn" for _, s in res["checks"])
            res["status"] = "ok_with_warnings" if warned else "ok"
            log.info(f"{sid}: read {out.rows_read}, new {counts['new']}, unchanged {counts['unchanged']}, "
                     f"revised {counts['revised']}, rejected {res['rejected']}")
    except Exception as exc:  # isolation: this source fails, the others carry on
        res["status"] = "failed"
        res["error"] = f"{type(exc).__name__}: {exc}"
        log.error(f"{sid} failed: {res['error']}")
        log.debug(traceback.format_exc())
    conn.execute("UPDATE connector_runs SET finished_at=?, status=?, rows_read=?, rows_new=?, rows_unchanged=?,"
                 " rows_revised=?, rows_rejected=?, error=? WHERE id=?",
                 (datetime.now(timezone.utc).isoformat(timespec="seconds"), res["status"], res["read"], res["new"],
                  res["unchanged"], res["revised"], res["rejected"], res["error"], cid))
    conn.commit()
    return res
