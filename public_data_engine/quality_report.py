"""Data quality report (Markdown) for one run."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from public_data_engine.settings import Paths

VERDICT_TEXT = {
    "PASSED": "All sources completed and every blocking check passed.",
    "PASSED WITH WARNINGS": "Data was stored, but warnings need reading before the data is used.",
    "FAILED": "At least one source failed or failed validation. Do not start analysis on the affected source until fixed.",
}


def verdict(statuses: list[str], any_warning: bool) -> str:
    if any(s in ("failed", "validation_failed") for s in statuses):
        return "FAILED"
    return "PASSED WITH WARNINGS" if any_warning or any(s == "ok_with_warnings" for s in statuses) else "PASSED"


def build_report(conn: sqlite3.Connection, run_id: str, paths: Paths) -> Path:
    run = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    cons = conn.execute("SELECT * FROM connector_runs WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    checks = conn.execute("SELECT * FROM quality_checks WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    any_warn = any(c["status"] == "warn" for c in checks)
    v = verdict([c["status"] for c in cons], any_warn)
    L = [f"# Data quality report: run {run_id}", "",
         f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} · engine {run['engine_version']} · "
         f"settings fingerprint `{run['config_hash']}` · settings file `{run['config_path']}`", "",
         f"## Verdict: {v}", "", VERDICT_TEXT[v], "",
         "## Sources", "", "| Source | Status | Read | New | Unchanged | Revised | Rejected |", "|---|---|---|---|---|---|---|"]
    for c in cons:
        L.append(f"| {c['source_id']} | {c['status']} | {c['rows_read']} | {c['rows_new']} | {c['rows_unchanged']} | "
                 f"{c['rows_revised']} | {c['rows_rejected']} |")
    errs = [c for c in cons if c["error"]]
    if errs:
        L += ["", "## Errors", ""]
        L += [f"- **{c['source_id']}**: {c['error']}" for c in errs]
    for c in cons:
        rows = [k for k in checks if k["source_id"] == c["source_id"]]
        if not rows:
            continue
        L += ["", f"## Checks: {c['source_id']}", "", "| Check | Severity | Result | Detail |", "|---|---|---|---|"]
        for k in rows:
            res = {"pass": "pass", "warn": "WARNING", "fail": "FAIL"}.get(k["status"], k["status"])
            L.append(f"| {k['check_name']} | {k['severity']} | {res} | {str(k['detail']).replace('|', '/')} |")
        if c["status"] == "validation_failed":
            L += ["", f"Because a blocking check failed, **no {c['source_id']} records were written** this run. "
                  "The original files were still saved."]
    rev = conn.execute("SELECT * FROM revisions WHERE run_id=? ORDER BY id LIMIT 25", (run_id,)).fetchall()
    L += ["", "## Revisions detected this run", ""]
    if rev:
        L += ["| Source | Series | Period | Old value | New value |", "|---|---|---|---|---|"]
        L += [f"| {r['source_id']} | {r['series_key']} | {r['period_key']} | {r['old_value']} | {r['new_value']} |" for r in rev]
        L += ["", "Full list: `revisions_%s.csv`." % run_id]
    else:
        L.append("None.")
    rej = conn.execute("SELECT source_id, reason, COUNT(*) n FROM rejected_records WHERE run_id=? GROUP BY 1,2", (run_id,)).fetchall()
    L += ["", "## Rejected records", ""]
    L += [f"- {r['source_id']}: {r['n']} × {r['reason']}" for r in rej] or ["None."]
    raws = conn.execute("SELECT source_id, name, sha256, bytes, duplicate_of FROM raw_files WHERE run_id=? ORDER BY raw_id", (run_id,)).fetchall()
    L += ["", "## Original files saved this run", "", "| Source | File | Bytes | SHA-256 (first 12) | Note |", "|---|---|---|---|---|"]
    L += [f"| {r['source_id']} | {r['name']} | {r['bytes']} | {r['sha256'][:12]} | "
          f"{'identical to an earlier download' if r['duplicate_of'] else 'stored'} |" for r in raws]
    text = "\n".join(L) + "\n"
    paths.reports.mkdir(parents=True, exist_ok=True)
    p = paths.reports / f"data_quality_{run_id}.md"
    p.write_text(text, encoding="utf-8")
    (paths.reports / "data_quality_latest.md").write_text(text, encoding="utf-8")
    return p
