"""Google Trends connector: reads CSV files exported by hand from the Trends website.

Why not automatic: the only access route documented by Google for this use is
the Download button on the Trends page (Google Trends help, "Export, embed, and
cite Trends data"). The official API is an alpha that needs an application, and
third-party scrapers have not been verified as permitted, so none is used.

Workflow: ``python -m public_data_engine trends-plan`` prints the exact Trends
links; open each, click Download, save the CSV into ``public_data/inbox/google_trends``.

STATUS: the parser follows Google's documented CSV layout (a "Category:" line, a
blank line, then a header such as ``Week,winter coat: (Canada)``). It has been
unit-tested only on files built in that layout, not yet on a real export. If a
real export fails to parse, the failure is reported with the file name.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from public_data_engine.connectors.base import BaseConnector
from public_data_engine.logging_setup import get_logger
from public_data_engine.models import CheckResult, ConnectorOutput, is_number

SOURCE_ID = "google_trends"
_HEADER_RE = re.compile(r"^(?P<term>.*?):\s*\((?P<geo>.*)\)\s*$")
_PERIOD_WORDS = {"day": "day", "week": "week", "month": "month", "time": "day"}


def _enabled_geos(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return [g for g in cfg.get("geographies", []) if g.get("enabled", True)]


def build_batches(cfg: dict[str, Any]) -> list[list[str]]:
    """Split the configured terms into chart-sized batches (Trends compares at most 5)."""
    size = max(1, min(5, int(cfg.get("batch_size", 5))))
    anchor = cfg.get("anchor_term")
    terms = [t for t in cfg.get("terms", []) if t != anchor]
    per = size - 1 if anchor else size
    batches = [terms[i:i + per] for i in range(0, len(terms), per)]
    return [([anchor] if anchor else []) + b for b in batches]


def explore_url(terms: list[str], geo_code: str, start_month: str, end_month: str | None) -> str:
    start = f"{start_month}-01"
    if end_month:
        y, m = int(end_month[:4]), int(end_month[5:7])
        nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
        end = (nxt - timedelta(days=1)).isoformat()
    else:
        end = date.today().isoformat()
    return ("https://trends.google.com/trends/explore?date=" + quote(f"{start} {end}") +
            f"&geo={geo_code}&q=" + ",".join(quote(t) for t in terms))


def plan(cfg: dict[str, Any], start_month: str, end_month: str | None) -> list[dict[str, str]]:
    rows = []
    for g in _enabled_geos(cfg):
        for i, batch in enumerate(build_batches(cfg), 1):
            rows.append({"geography": g["label"], "geo_code": g["code"], "batch": str(i),
                         "terms": ", ".join(batch), "url": explore_url(batch, g["code"], start_month, end_month)})
    return rows


def batch_signature(terms: list[str]) -> str:
    return hashlib.sha256("|".join(sorted(terms)).encode("utf-8")).hexdigest()[:8]


def _parse_date(text: str, kind: str) -> tuple[str, str, str]:
    """Return (period_key, period_start, period_end) for a Trends date cell."""
    text = text.strip()
    if kind == "month" or re.fullmatch(r"\d{4}-\d{2}", text):
        y, m = int(text[:4]), int(text[5:7])
        nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
        return text[:7], f"{text[:7]}-01", (nxt - timedelta(days=1)).isoformat()
    d = date.fromisoformat(text[:10])
    end = d + timedelta(days=6) if kind == "week" else d
    return d.isoformat(), d.isoformat(), end.isoformat()


def parse_trends_csv(text: str) -> tuple[str, list[tuple[str, str, str, str]], list[str]]:
    """Parse one export. Returns (period_kind, [(term, geo_label, date_text, raw_value)], terms_in_header)."""
    lines = text.lstrip("﻿").splitlines()
    header_idx = next((i for i, ln in enumerate(lines)
                       if ln.split(",")[0].strip().lower() in _PERIOD_WORDS and len(ln.split(",")) > 1), None)
    if header_idx is None:
        raise ValueError("no header row starting with Day, Week or Month was found")
    reader = csv.reader(io.StringIO("\n".join(lines[header_idx:])))
    header = next(reader)
    kind = _PERIOD_WORDS[header[0].strip().lower()]
    cols = []
    for h in header[1:]:
        m = _HEADER_RE.match(h.strip())
        if not m:
            raise ValueError(f"column header {h!r} is not in the 'term: (Geography)' form")
        cols.append((m.group("term").strip(), m.group("geo").strip()))
    rows = []
    for row in reader:
        if not row or not row[0].strip():
            break  # blank line ends the time-series section
        for (term, geo), raw in zip(cols, row[1:]):
            rows.append((term, geo, row[0].strip(), raw.strip()))
    return kind, rows, [c[0] for c in cols]


class GoogleTrendsConnector(BaseConnector):
    source_id = SOURCE_ID

    def extract(self) -> ConnectorOutput:
        log = get_logger(SOURCE_ID)
        ctx, cfg, out = self.ctx, self.cfg, ConnectorOutput()
        inbox: Path = ctx.paths.inbox_trends
        inbox.mkdir(parents=True, exist_ok=True)
        files = sorted(p for p in inbox.glob("*.csv") if p.is_file())
        out.checks.append(CheckResult(
            "export_files_found", "fail", bool(files),
            f"{len(files)} CSV file(s) in {inbox}" if files else
            f"No CSV files in {inbox}. Run 'python -m public_data_engine trends-plan', export each link, "
            "save the CSVs there and run again.", 0 if files else 1))
        if not files:
            return out

        geo_by_label = {g["label"].strip().lower(): g for g in cfg.get("geographies", [])}
        enabled_codes = {g["code"] for g in _enabled_geos(cfg)}
        configured_terms = {t.lower() for t in cfg.get("terms", [])}
        seen: set[tuple[str, str]] = set()
        bad_geo, bad_dates, bad_range, bad_dups, no_peak, unparsed, unconfigured = [], [], [], [], [], [], set()
        values_by_series: dict[str, list[float]] = defaultdict(list)
        end_cap = ctx.period_end

        for path in files:
            content = path.read_bytes()
            try:
                kind, rows, terms = parse_trends_csv(content.decode("utf-8-sig"))
            except Exception as exc:
                unparsed.append(f"{path.name}: {exc}")
                log.error("Could not parse %s: %s", path.name, exc)
                continue
            m = re.search(r"(\d{8})", path.name)
            pulled = (datetime.strptime(m.group(1), "%Y%m%d").date().isoformat() if m else
                      datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date().isoformat())
            geo_labels = {geo for _, geo, _, _ in rows}
            unknown = [g for g in geo_labels if g.strip().lower() not in geo_by_label]
            if unknown:
                bad_geo.append(f"{path.name}: {', '.join(unknown)}")
                continue
            sig = batch_signature(terms)
            raw_id = ctx.rawstore.save(SOURCE_ID, path.name, content, url=str(path), http_status=None,
                                       content_type="text/csv", reporting_period=f"{ctx.period_start} to {end_cap or 'latest'}",
                                       notes=f"manual export; pulled {pulled}; terms: {', '.join(terms)}")
            out.raw_ids.append(raw_id)
            per_series_keys: dict[str, list[str]] = defaultdict(list)
            peak = 0.0
            for term, geo_label, dtext, raw in rows:
                geo = geo_by_label[geo_label.strip().lower()]
                if term.lower() not in configured_terms:
                    unconfigured.add(term)
                try:
                    key, start, end = _parse_date(dtext, kind)
                except Exception:
                    bad_dates.append(f"{path.name}: unreadable date {dtext!r}")
                    continue
                if key[:7] < ctx.period_start or (end_cap and key[:7] > end_cap):
                    continue
                out.rows_read += 1
                flags = []
                if raw.startswith("<"):
                    value, flags = 0.0, ["below_1"]
                elif is_number(raw.replace(",", "")) if raw else False:
                    value = float(raw.replace(",", ""))
                else:
                    out.rejected.append((f"value {raw!r} is not a number", {"file": path.name, "term": term, "date": dtext}))
                    continue
                if not 0 <= value <= 100:
                    bad_range.append(f"{path.name}: {term} {dtext} = {value}")
                    continue
                peak = max(peak, value)
                series_key = f"gtrends|{geo['code']}|{term}|{sig}"
                per_series_keys[series_key].append(key)
                values_by_series[series_key].append(value)
                seen.add((geo["code"], term.lower()))
                out.records.append({
                    "source_id": SOURCE_ID, "series_key": series_key,
                    "series_label": f"{term} ({geo['label']})", "geography": geo["label"], "category": term,
                    "metric": "search_interest_index", "period_type": kind, "period_key": key,
                    "period_start": start, "period_end": end, "value": value, "unit": "index_0_100",
                    "scalar_factor": 1, "currency": None, "value_in_base_units": None,
                    "evidence_tier": "proxy", "is_sales_evidence": False, "status_code": None,
                    "revision_flag": "", "quality_flags": ";".join(flags), "release_time": pulled,
                    "source_url": explore_url(terms, geo["code"], ctx.period_start, end_cap),
                    "raw_file_id": raw_id,
                    "extra": {"batch_signature": sig, "batch_terms": terms, "file": path.name,
                              "pulled_date": pulled, "url_reconstructed": True, "geo_code": geo["code"]},
                })
            for sk, keys in per_series_keys.items():
                if len(keys) != len(set(keys)):
                    bad_dups.append(f"{path.name}: {sk}")
            if rows and peak < 100:
                no_peak.append(path.name)

        out.checks.append(CheckResult("files_parsed", "fail", not unparsed,
                                      f"all {len(files)} file(s) parsed" if not unparsed else "; ".join(unparsed), len(unparsed)))
        out.checks.append(CheckResult("geography_recognised", "fail", not bad_geo,
                                      "all geographies match the settings" if not bad_geo
                                      else "geography not in settings: " + "; ".join(bad_geo), len(bad_geo)))
        out.checks.append(CheckResult("dates_readable", "fail", not bad_dates,
                                      "all dates readable" if not bad_dates else "; ".join(bad_dates[:5]), len(bad_dates)))
        out.checks.append(CheckResult("values_between_0_and_100", "fail", not bad_range,
                                      "all values within 0 to 100" if not bad_range else "; ".join(bad_range[:5]), len(bad_range)))
        out.checks.append(CheckResult("no_duplicate_periods", "fail", not bad_dups,
                                      "no duplicate periods" if not bad_dups else "; ".join(bad_dups[:5]), len(bad_dups)))
        # continuity per series
        gap_msgs = _continuity(out.records)
        out.checks.append(CheckResult("period_continuity", "fail", not gap_msgs,
                                      "no missing periods" if not gap_msgs else "; ".join(gap_msgs[:5]), len(gap_msgs)))
        out.checks.append(CheckResult("peak_of_100_in_each_export", "warn", not no_peak,
                                      "every export reaches 100 (Trends scales to the peak)" if not no_peak
                                      else "no value of 100 in: " + ", ".join(no_peak) +
                                           " (period filter may have cut the peak, or the export is not a single scaled chart)", len(no_peak)))
        out.checks.append(CheckResult("terms_match_settings", "warn", not unconfigured,
                                      "all terms are in the settings" if not unconfigured
                                      else "terms not in settings: " + ", ".join(sorted(unconfigured)), len(unconfigured)))
        expected = {(c, t.lower()) for c in enabled_codes for t in cfg.get("terms", [])}
        missing = sorted(expected - seen)
        out.checks.append(CheckResult("all_planned_exports_present", "warn", not missing,
                                      "every planned geography and term was exported" if not missing
                                      else "missing: " + "; ".join(f"{c}/{t}" for c, t in missing[:12]) +
                                           (" ..." if len(missing) > 12 else ""), len(missing)))
        thr = float(cfg.get("min_median_index", 10))
        low_keys = {sk for sk, v in values_by_series.items() if v and statistics.median(v) < thr}
        low = sorted(f"{sk.split('|')[2]} ({sk.split('|')[1]}) median {statistics.median(values_by_series[sk]):.0f}"
                     for sk in low_keys)
        out.checks.append(CheckResult("low_volume_terms", "warn", not low,
                                      "every series has a median index of at least %g" % thr if not low
                                      else "below the median threshold %g: %s" % (thr, "; ".join(low)), len(low)))
        for rec in out.records:
            if rec["series_key"] in low_keys:
                flags = [f for f in rec["quality_flags"].split(";") if f] + ["low_median_index"]
                rec["quality_flags"] = ";".join(dict.fromkeys(flags))
        return out


def _continuity(records: list[dict[str, Any]]) -> list[str]:
    by: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in records:
        by[r["series_key"]].append((r["period_start"], r["period_type"]))
    msgs = []
    for sk, items in by.items():
        kind = items[0][1]
        starts = sorted(date.fromisoformat(s) for s, _ in items)
        if kind == "week":
            step_ok = lambda a, b: (b - a).days == 7
        elif kind == "day":
            step_ok = lambda a, b: (b - a).days == 1
        else:
            step_ok = lambda a, b: (b.year * 12 + b.month) - (a.year * 12 + a.month) == 1
        bad = [f"{a} to {b}" for a, b in zip(starts, starts[1:]) if not step_ok(a, b)]
        if bad:
            msgs.append(f"{sk.split('|')[2]} ({sk.split('|')[1]}): gap at {bad[0]}")
    return msgs
