"""Write the clean CSVs, the unified dataset and the metadata files from the database."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from public_data_engine import __version__
from public_data_engine.models import STANDARD_COLUMNS
from public_data_engine.settings import Paths

CLEAN_NAMES = {
    "statcan": "statcan_retail_commodity_sales.csv",
    "aritzia": "aritzia_quarterly_revenue.csv",
    "google_trends": "google_trends_interest.csv",
}


def _frame(conn: sqlite3.Connection, where: str = "", params: tuple = ()) -> pd.DataFrame:
    cols = ", ".join(STANDARD_COLUMNS)
    df = pd.read_sql_query(
        f"SELECT {cols}, extra_json FROM observations {where} "
        "ORDER BY source_id, series_key, period_type, period_key, version_no", conn, params=params)
    return df


def export_clean(conn: sqlite3.Connection, paths: Paths) -> list[Path]:
    paths.clean.mkdir(parents=True, exist_ok=True)
    written = []
    for sid, name in CLEAN_NAMES.items():
        df = _frame(conn, "WHERE is_current=1 AND source_id=?", (sid,))
        if df.empty:
            continue
        p = paths.clean / name
        df.drop(columns=["extra_json"]).to_csv(p, index=False, encoding="utf-8")
        written.append(p)
        if sid == "google_trends":
            m = trends_monthly(df)
            if not m.empty:
                mp = paths.clean / "google_trends_interest_monthly.csv"
                m.to_csv(mp, index=False, encoding="utf-8")
                written.append(mp)
    return written


def trends_monthly(df: pd.DataFrame) -> pd.DataFrame:
    """Standardise Trends rows to calendar months (mean of the periods that start in the month).

    This is formatting, not analysis. Months with fewer periods than a full month are flagged.
    """
    if df.empty:
        return pd.DataFrame()
    d = df.copy()
    d["month"] = d["period_start"].str[:7]
    d["batch_signature"] = d["extra_json"].map(lambda s: json.loads(s or "{}").get("batch_signature"))
    g = d.groupby(["series_key", "geography", "category", "batch_signature", "period_type", "month"], as_index=False).agg(
        mean_index=("value", "mean"), n_periods=("value", "size"))
    full = {"week": 4, "day": 28, "month": 1}
    g["partial_month"] = g.apply(lambda r: r["n_periods"] < full.get(r["period_type"], 1), axis=1)
    g["mean_index"] = g["mean_index"].round(3)
    g["evidence_tier"] = "proxy"
    g["is_sales_evidence"] = False
    return g


def export_unified(conn: sqlite3.Connection, paths: Paths, run_id: str, excel: bool = False) -> list[Path]:
    paths.unified.mkdir(parents=True, exist_ok=True)
    cur = _frame(conn, "WHERE is_current=1").drop(columns=["extra_json"])
    hist = _frame(conn).drop(columns=["extra_json"])
    written = []
    p = paths.unified / "observations_current.csv"
    cur.to_csv(p, index=False, encoding="utf-8")
    written.append(p)
    p = paths.unified / "observations_history.csv"
    hist.to_csv(p, index=False, encoding="utf-8")
    written.append(p)
    if excel:
        xp = paths.unified / "observations_current.xlsx"
        cur.to_excel(xp, index=False, sheet_name="observations_current")
        written.append(xp)
    vp = paths.unified / "VERSION.json"
    vp.write_text(json.dumps({
        "run_id": run_id, "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "engine_version": __version__, "rows_current": int(len(cur)), "rows_history": int(len(hist)),
        "sources": sorted(cur["source_id"].unique().tolist()) if not cur.empty else [],
    }, indent=2), encoding="utf-8")
    written.append(vp)
    return written


def export_metadata(conn: sqlite3.Connection, paths: Paths, run_id: str) -> list[Path]:
    paths.registry.mkdir(parents=True, exist_ok=True)
    paths.reports.mkdir(parents=True, exist_ok=True)
    written = []
    jobs = [
        (paths.registry / "source_registry.csv", "SELECT * FROM source_registry ORDER BY source_id", ()),
        (paths.registry / "raw_files.csv", "SELECT * FROM raw_files ORDER BY raw_id", ()),
        (paths.reports / "execution_log.csv",
         "SELECT c.run_id, c.source_id, c.started_at, c.finished_at, c.status, c.rows_read, c.rows_new, c.rows_unchanged,"
         " c.rows_revised, c.rows_rejected, c.error FROM connector_runs c ORDER BY c.id", ()),
        (paths.reports / f"revisions_{run_id}.csv", "SELECT * FROM revisions WHERE run_id=? ORDER BY id", (run_id,)),
        (paths.reports / f"events_{run_id}.csv", "SELECT * FROM run_events WHERE run_id=? ORDER BY id", (run_id,)),
    ]
    for path, sql, params in jobs:
        pd.read_sql_query(sql, conn, params=params).to_csv(path, index=False, encoding="utf-8")
        written.append(path)
    return written
