"""Statistics Canada connector (Web Data Service, the official REST API).

Route verified 2026-12-04 against table 20-10-0080-01 (Retail Commodity Survey):
  getCubeMetadata -> getSeriesInfoFromCubePidCoord -> getDataFromVectorsAndLatestNPeriods
Vector ids are resolved at run time from the NAPCS classification code in the
config, so no id is hard-coded. Original responses are stored byte-for-byte.
"""

from __future__ import annotations

import calendar
import json
from collections import defaultdict
from datetime import date
from typing import Any

from public_data_engine.connectors.base import BaseConnector
from public_data_engine.logging_setup import get_logger
from public_data_engine.models import SCALAR_FACTOR, CheckResult, ConnectorOutput, is_number

SOURCE_ID = "statcan"
BASE = "https://www150.statcan.gc.ca/t1/wds/rest/"
REVISION_FLAG = {0: "", 1: "preliminary", 3: "revised"}
CAUTION_STATUS = {7: "use_with_caution", 8: "too_unreliable"}


class ConnectorError(Exception):
    pass


def _months_between(start: str, end: str) -> list[str]:
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    out = []
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _json(result: Any, what: str) -> Any:
    try:
        return json.loads(result.content.decode("utf-8"))
    except Exception as exc:
        raise ConnectorError(f"{what}: response was not JSON (is the site returning a web page?): {exc}") from exc


def _check_success(payload: Any, what: str) -> None:
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if str(item.get("status", "")).upper() != "SUCCESS":
            raise ConnectorError(f"{what}: Statistics Canada returned status {item.get('status')!r}: {item.get('object')!r}")


def _find_member(dim: dict[str, Any], *, code: str | None = None, name: str | None = None) -> dict[str, Any] | None:
    for m in dim.get("member", []):
        if code is not None and str(m.get("classificationCode")) == str(code):
            return m
        if name is not None and str(m.get("memberNameEn", "")).strip().lower() == name.strip().lower():
            return m
    return None


class StatCanConnector(BaseConnector):
    source_id = SOURCE_ID

    def extract(self) -> ConnectorOutput:
        log = get_logger(SOURCE_ID)
        ctx, cfg, out = self.ctx, self.cfg, ConnectorOutput()
        pid = int(cfg["product_id"])
        period = f"{ctx.period_start} to {ctx.period_end or 'latest'}"

        # 1. Table metadata
        url = BASE + "getCubeMetadata"
        res = ctx.http.post_json(url, [{"productId": pid}], source_id=SOURCE_ID)
        meta_raw = ctx.rawstore.save(SOURCE_ID, f"cube_metadata_{pid}.json", res.content, url=url,
                                     http_status=res.status, content_type=res.content_type, reporting_period=period)
        out.raw_ids.append(meta_raw)
        meta = _json(res, "getCubeMetadata")
        _check_success(meta, "getCubeMetadata")
        cube = meta[0]["object"]
        cube_end = str(cube["cubeEndDate"])[:7]
        cube_start = str(cube["cubeStartDate"])[:7]
        log.info("Table %s '%s': %s to %s, released %s", pid, cube.get("cubeTitleEn"), cube_start, cube_end,
                 cube.get("releaseTime"))
        dims = sorted(cube["dimension"], key=lambda d: d["dimensionPositionId"])
        if len(dims) < 2:
            raise ConnectorError("Table has fewer than two dimensions; this connector expects geography + commodity.")

        # 2. Resolve configured series to coordinates
        wanted: list[dict[str, Any]] = []
        unresolved: list[str] = []
        for s in cfg["series"]:
            geo = _find_member(dims[0], name=s.get("geography", "Canada"))
            com = _find_member(dims[1], code=s["commodity_code"])
            if geo is None or com is None:
                unresolved.append(s["key"])
                continue
            coord = ".".join([str(geo["memberId"]), str(com["memberId"])] + ["0"] * 8)
            wanted.append({**s, "coordinate": coord, "commodity_name": com["memberNameEn"],
                           "geography_name": geo["memberNameEn"]})
        out.checks.append(CheckResult("series_resolved", "fail", not unresolved,
                                      "all configured series found in the table" if not unresolved
                                      else "not found in table metadata: " + ", ".join(unresolved), len(unresolved)))
        if not wanted:
            return out

        # 3. Series info (vector ids, scale, unit code)
        url = BASE + "getSeriesInfoFromCubePidCoord"
        res = ctx.http.post_json(url, [{"productId": pid, "coordinate": w["coordinate"]} for w in wanted], source_id=SOURCE_ID)
        out.raw_ids.append(ctx.rawstore.save(SOURCE_ID, f"series_info_{pid}.json", res.content, url=url,
                                             http_status=res.status, content_type=res.content_type, reporting_period=period))
        info = _json(res, "getSeriesInfoFromCubePidCoord")
        _check_success(info, "getSeriesInfoFromCubePidCoord")
        for w, i in zip(wanted, info):
            o = i["object"]
            w.update(vector_id=int(o["vectorId"]), series_title=o.get("SeriesTitleEn"),
                     scalar_code=int(o["scalarFactorCode"]), uom_code=o.get("memberUomCode"))

        # 4. Data: latest N periods covering the requested start, then filter locally
        n_periods = min(600, max(1, len(_months_between(ctx.period_start, cube_end))))
        url = BASE + "getDataFromVectorsAndLatestNPeriods"
        res = ctx.http.post_json(url, [{"vectorId": w["vector_id"], "latestN": n_periods} for w in wanted], source_id=SOURCE_ID)
        data_raw = ctx.rawstore.save(SOURCE_ID, f"series_data_{pid}.json", res.content, url=url, http_status=res.status,
                                     content_type=res.content_type, reporting_period=period)
        out.raw_ids.append(data_raw)
        payload = _json(res, "getDataFromVectorsAndLatestNPeriods")
        _check_success(payload, "getDataFromVectorsAndLatestNPeriods")

        # Optional audit copy of the official full-table download
        if cfg.get("download_full_table"):
            self._download_full_table(pid, cfg.get("language", "en"), out, period)

        # 5. Standardise
        requested_end = ctx.period_end or cube_end
        by_series: dict[str, list[str]] = defaultdict(list)
        release_years: set[str] = set()
        for w, item in zip(wanted, payload):
            points = item["object"].get("vectorDataPoint", [])
            for p in points:
                key = str(p["refPer"])[:7]
                if key < ctx.period_start or key > requested_end:
                    continue
                out.rows_read += 1
                rec = self._record(w, p, pid, data_raw, url)
                if not is_number(p.get("value")) or float(p["value"]) < 0:
                    out.rejected.append(("value missing, non-numeric or negative", rec))
                    continue
                out.records.append(rec)
                by_series[w["key"]].append(key)
                if p.get("releaseTime"):
                    release_years.add(str(p["releaseTime"])[:4])

        self._validate(out, wanted, by_series, release_years, cube_start, cube_end, requested_end)
        return out

    # ------------------------------------------------------------------
    def _record(self, w: dict[str, Any], p: dict[str, Any], pid: int, raw_id: int, url: str) -> dict[str, Any]:
        ref = str(p["refPer"])[:10]
        y, m = int(ref[:4]), int(ref[5:7])
        scalar_code = int(p.get("scalarFactorCode", w["scalar_code"]))
        factor = SCALAR_FACTOR.get(scalar_code, 1)
        value = float(p["value"]) if is_number(p.get("value")) else None
        status = p.get("statusCode")
        flags = []
        if status in CAUTION_STATUS:
            flags.append(CAUTION_STATUS[status])
        if p.get("securityLevelCode"):
            flags.append("suppressed")
        return {
            "source_id": SOURCE_ID,
            "series_key": f"{pid}|{w['coordinate']}|{w['key']}",
            "series_label": w.get("series_title") or w["label"],
            "geography": w["geography_name"], "category": w["commodity_name"], "metric": "retail_sales",
            "period_type": "month", "period_key": ref[:7], "period_start": ref,
            "period_end": date(y, m, calendar.monthrange(y, m)[1]).isoformat(),
            "value": value, "unit": "CAD", "scalar_factor": factor, "currency": "CAD",
            "value_in_base_units": None if value is None else value * factor,
            "evidence_tier": "S3", "is_sales_evidence": True,
            "status_code": None if status is None else str(status),
            "revision_flag": REVISION_FLAG.get(p.get("symbolCode", 0), f"symbol_{p.get('symbolCode')}"),
            "quality_flags": ";".join(flags), "release_time": p.get("releaseTime"),
            "source_url": f"https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid={pid}01",
            "raw_file_id": raw_id,
            "extra": {"vector_id": w["vector_id"], "coordinate": w["coordinate"],
                      "scalar_factor_code": scalar_code, "uom_code": w.get("uom_code"),
                      "api_url": url, "commodity_code": w["commodity_code"]},
        }

    def _download_full_table(self, pid: int, lang: str, out: ConnectorOutput, period: str) -> None:
        log = get_logger(SOURCE_ID)
        ctx = self.ctx
        try:
            url = f"{BASE}getFullTableDownloadCSV/{pid}/{lang}"
            res = ctx.http.get(url, source_id=SOURCE_ID)
            info = _json(res, "getFullTableDownloadCSV")
            _check_success(info, "getFullTableDownloadCSV")
            zip_url = info["object"]
            ctx.rawstore.save(SOURCE_ID, f"full_table_link_{pid}.json", res.content, url=url, http_status=res.status,
                              content_type=res.content_type, reporting_period=period)
            z = ctx.http.get(zip_url, source_id=SOURCE_ID)
            out.raw_ids.append(ctx.rawstore.save(SOURCE_ID, f"full_table_{pid}_{lang}.zip", z.content, url=zip_url,
                                                 http_status=z.status, content_type=z.content_type,
                                                 reporting_period=period, notes="official full-table CSV, audit copy only"))
            out.checks.append(CheckResult("full_table_audit_copy", "info", True, f"saved {len(z.content)} bytes"))
        except Exception as exc:  # optional step must not fail the connector
            log.warning("Optional full-table download failed: %s", exc)
            out.checks.append(CheckResult("full_table_audit_copy", "warn", False, f"not saved: {exc}"))

    def _validate(self, out: ConnectorOutput, wanted: list[dict[str, Any]], by_series: dict[str, list[str]],
                  release_years: set[str], cube_start: str, cube_end: str, requested_end: str) -> None:
        ctx = self.ctx
        expected_start = max(ctx.period_start, cube_start)
        gaps, dups, empty = [], [], []
        for w in wanted:
            keys = by_series.get(w["key"], [])
            if not keys:
                empty.append(w["key"])
                continue
            if len(keys) != len(set(keys)):
                dups.append(w["key"])
            full = _months_between(min(keys), max(keys))
            missing = sorted(set(full) - set(keys))
            if missing:
                gaps.append(f"{w['key']}: missing {', '.join(missing[:6])}{'...' if len(missing) > 6 else ''}")
        out.checks.append(CheckResult("series_have_data", "fail", not empty,
                                      "every series returned data" if not empty else "no data for: " + ", ".join(empty), len(empty)))
        out.checks.append(CheckResult("period_continuity", "fail", not gaps,
                                      "no missing months" if not gaps else "; ".join(gaps), len(gaps)))
        out.checks.append(CheckResult("no_duplicate_periods", "fail", not dups,
                                      "no duplicate months" if not dups else "duplicates in: " + ", ".join(dups), len(dups)))
        out.checks.append(CheckResult("rejected_records", "warn", not out.rejected,
                                      "no records rejected" if not out.rejected else f"{len(out.rejected)} record(s) rejected",
                                      len(out.rejected)))
        all_keys = [k for v in by_series.values() for k in v]
        if all_keys:
            first, last = min(all_keys), max(all_keys)
            out.checks.append(CheckResult("starts_at_requested_period", "warn", first == expected_start,
                                          f"first month {first}, expected {expected_start}"))
            expected_last = min(requested_end, cube_end)
            out.checks.append(CheckResult("ends_at_published_period", "warn", last == expected_last,
                                          f"last month {last}, expected {expected_last} (table end {cube_end})"))
        caution = [r for r in out.records if r.get("quality_flags")]
        out.checks.append(CheckResult("quality_codes", "warn", not caution,
                                      "no records flagged by Statistics Canada quality codes" if not caution
                                      else f"{len(caution)} record(s) flagged", len(caution)))
        mixed = len(release_years) > 1
        out.checks.append(CheckResult(
            "mixed_release_vintage", "warn", not mixed,
            "all records share one release year" if not mixed else
            "records come from different release years (" + ", ".join(sorted(release_years)) +
            "): older months may not have been revised with the same weights as newer months"))
