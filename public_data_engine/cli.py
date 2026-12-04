"""Command line: ``python -m public_data_engine <command>``."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from public_data_engine.connectors import CONNECTORS
from public_data_engine.connectors.google_trends import plan
from public_data_engine.db import connect
from public_data_engine.runner import run_extraction
from public_data_engine.settings import (EXAMPLE_CONFIG, USER_CONFIG, ConfigError, Paths, apply_overrides,
                                         default_data_root, load_settings, validate_settings)


def _settings(args):
    s = load_settings(args.config)
    return apply_overrides(s, getattr(args, "start", None), getattr(args, "end", None))


def cmd_init(args) -> int:
    if USER_CONFIG.exists():
        print(f"Settings file already exists: {USER_CONFIG}")
    else:
        shutil.copyfile(EXAMPLE_CONFIG, USER_CONFIG)
        print(f"Created your settings file: {USER_CONFIG}")
    paths = Paths(default_data_root())
    paths.make_all()
    print(f"Data folders ready under: {paths.root}")
    return 0


def cmd_check(args) -> int:
    s = _settings(args)
    problems = validate_settings(s)
    print(f"Settings file: {s.source_path}")
    if problems:
        print("PROBLEMS:\n- " + "\n- ".join(problems))
        return 2
    print("Settings are valid. Enabled sources:", ", ".join(s.enabled_sources()))
    return 0


def cmd_run(args) -> int:
    s = _settings(args)
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    try:
        r = run_extraction(s, only=only, excel=args.excel)
    except ConfigError as exc:
        print(f"\nCannot run: {exc}")
        return 2
    print("\n==== RESULT ====")
    print(f"Run id: {r['run_id']}   Verdict: {r['verdict']}")
    for sid, v in r["sources"].items():
        print(f"  {sid:14s} {v['status']:18s} read={v['read']} new={v['new']} unchanged={v['unchanged']} "
              f"revised={v['revised']} rejected={v['rejected']}" + (f"\n      reason: {v['error']}" if v["error"] else ""))
    if "quality_report" in r:
        print(f"Quality report: {r['quality_report']}")
    print(f"Outputs under: {r['paths'].root}")
    return 0 if r["verdict"] != "FAILED" else 1


def cmd_trends_plan(args) -> int:
    s = _settings(args)
    cfg = s.source("google_trends")
    items = plan(cfg, str(s.data["period"]["start"]), s.data["period"].get("end"))
    inbox = Paths(default_data_root()).inbox_trends
    print(f"Export each link below from Google Trends (Download icon, CSV) into:\n  {inbox}\n")
    for i, it in enumerate(items, 1):
        print(f"{i}. {it['geography']} | {it['terms']}\n   {it['url']}\n")
    return 0


def cmd_status(args) -> int:
    paths = Paths(default_data_root())
    if not paths.db_file.exists():
        print("No runs yet.")
        return 0
    conn = connect(paths.db_file)
    for r in conn.execute("SELECT run_id, status, started_at FROM runs ORDER BY started_at DESC LIMIT 10"):
        print(f"{r['run_id']}  {r['status']:18s} {r['started_at']}")
    for r in conn.execute("SELECT source_id, COUNT(*) n, MAX(period_key) latest FROM observations WHERE is_current=1 GROUP BY 1"):
        print(f"  {r['source_id']:14s} {r['n']} current records, latest period {r['latest']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="public_data_engine", description="Aaryatech public data extraction engine")
    p.add_argument("--config", help="path to a settings file (default: config/settings.yaml)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create settings.yaml and the data folders")
    sub.add_parser("check", help="validate the settings file")
    r = sub.add_parser("run", help="run the extraction")
    r.add_argument("--only", help=f"comma list of sources: {', '.join(CONNECTORS)}")
    r.add_argument("--start", help="first month, e.g. 2023-01")
    r.add_argument("--end", help="last month, e.g. 2026-08")
    r.add_argument("--excel", action="store_true", help="also write an .xlsx copy of the unified data")
    t = sub.add_parser("trends-plan", help="list the Google Trends exports to download by hand")
    t.add_argument("--start")
    t.add_argument("--end")
    sub.add_parser("status", help="show recent runs and record counts")
    args = p.parse_args(argv)
    return {"init": cmd_init, "check": cmd_check, "run": cmd_run, "trends-plan": cmd_trends_plan,
            "status": cmd_status}[args.command](args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
