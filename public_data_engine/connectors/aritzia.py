"""Aritzia connector: quarterly net revenue from the company's own press releases.

Each release lists net revenue by country (Canada, United States) and by channel
(retail, digital) in thousands of Canadian dollars, with the same quarter a year
earlier as comparatives. Both periods are stored; if a later release restates an
earlier quarter the change is detected as a revision.

Add a quarter by adding its release URL under ``sources.aritzia.releases`` in the
settings. If the website blocks the download, save the page as HTML into
``public_data/inbox/aritzia`` and set ``local_file`` (or name the file with the
fiscal label, for example ``Q2_2027.html``).

STATUS: parser written against and unit-tested on table rows captured from the
live Q2 FY2027 release (2026-12-04). It has not yet been run live from the engine.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from public_data_engine.connectors.base import BaseConnector
from public_data_engine.http_client import FetchError
from public_data_engine.logging_setup import get_logger
from public_data_engine.models import CheckResult, ConnectorOutput

SOURCE_ID = "aritzia"
_QUARTER_RE = re.compile(
    r"financial results for the\s+(first|second|third|fourth)\s+quarter\s+ended\s+([A-Z][a-z]+\.?\s+\d{1,2},\s+\d{4})"
    r"\s*\(\s*[\"“”']?(Q[1-4]\s+\d{4})[\"“”']?\s*\)", re.I)
_PUBLISHED_RE = re.compile(r"([A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})\s*/CNW/")
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _date(text: str) -> date:
    m = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2}),\s+(\d{4})", text.strip())
    if not m:
        raise ValueError(f"unreadable date {text!r}")
    return date(int(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2)))


def _cell(text: str) -> tuple[str, float] | None:
    t = text.replace("\xa0", " ").strip()
    if not t or t in {"$", "%", "-", "—"}:
        return None
    neg = t.startswith("(") and ")" in t
    pct = "%" in t
    num = re.sub(r"[^0-9.]", "", t)
    if not num or num.count(".") > 1:
        return None
    v = float(num) * (-1 if neg else 1)
    return ("pct" if pct else "amt", v)


def _rows(soup: BeautifulSoup) -> list[tuple[str, list[float], list[float]]]:
    """Every table row as (label, amounts, percents), in document order."""
    out = []
    for tr in soup.find_all("tr"):
        cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)).strip() for c in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if len(cells) < 2:
            continue
        amts, pcts = [], []
        for c in cells[1:]:
            p = _cell(c)
            if p:
                (pcts if p[0] == "pct" else amts).append(p[1])
        out.append((cells[0], amts, pcts))
    return out


def _norm(label: str) -> str:
    return re.sub(r"[\d,\s]*(growth)?$", "", label.lower()).strip() if "comparable" not in label.lower() else "comparable sales growth"


def parse_release(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True)
    q = _QUARTER_RE.search(text)
    if not q:
        raise ValueError("could not find the 'quarter ended <date> (\"Qn YYYY\")' sentence")
    pub = _PUBLISHED_RE.search(text)
    res: dict[str, Any] = {
        "quarter_word": q.group(1).lower(), "period_end": _date(q.group(2)),
        "fiscal_label": re.sub(r"\s+", " ", q.group(3).upper()),
        "published": _date(pub.group(1)) if pub else None,
        "currency_cad_thousands": bool(re.search(r"in thousands of Canadian dollars", text, re.I)),
    }
    rows = _rows(soup)
    occ: dict[str, list[tuple[list[float], list[float]]]] = {}
    for label, amts, pcts in rows:
        occ.setdefault(_norm(label), []).append((amts, pcts))

    def first(name: str, min_amts: int, min_pcts: int = 0):
        for amts, pcts in occ.get(name, []):
            if len(amts) >= min_amts and len(pcts) >= min_pcts:
                return amts, pcts
        return None

    res["retail"] = first("retail net revenue", 2, 1)
    res["digital"] = first("digital net revenue", 2, 1)
    res["total_channel"] = first("net revenue", 2, 1)
    res["us"] = first("united states net revenue", 4)
    res["canada"] = first("canada net revenue", 4)
    res["total_geo"] = first("net revenue", 4)
    res["comparable"] = first("comparable sales growth", 0, 4)
    return res


def prior_label(label: str) -> str:
    q, y = label.split()
    return f"{q} {int(y) - 1}"


class AritziaConnector(BaseConnector):
    source_id = SOURCE_ID

    def extract(self) -> ConnectorOutput:
        log = get_logger(SOURCE_ID)
        out = ConnectorOutput()
        releases = self.cfg.get("releases", [])
        for rel in releases:
            label = rel["fiscal_label"]
            try:
                self._one(rel, out)
            except Exception as exc:
                log.error("Release %s failed: %s", label, exc)
                out.checks.append(CheckResult(f"{label}: release_processed", "fail", False, str(exc), 1))
        return out

    def _load(self, rel: dict[str, Any]) -> tuple[bytes, str, int | None, str | None]:
        ctx = self.ctx
        label = rel["fiscal_label"]
        local = rel.get("local_file")
        if local:
            p = Path(local)
            p = p if p.is_absolute() else ctx.paths.inbox_aritzia / p
            return p.read_bytes(), str(p), None, "text/html"
        try:
            res = ctx.http.get(rel["url"], source_id=SOURCE_ID)
            return res.content, rel["url"], res.status, res.content_type
        except FetchError as exc:
            slug = label.replace(" ", "_").lower()
            for p in sorted(ctx.paths.inbox_aritzia.glob("*.htm*")):
                if slug in p.name.lower() or label.lower() in p.name.lower():
                    get_logger(SOURCE_ID).warning("Download failed (%s); using saved page %s", exc, p.name)
                    return p.read_bytes(), str(p), None, "text/html"
            raise

    def _one(self, rel: dict[str, Any], out: ConnectorOutput) -> None:
        ctx = self.ctx
        label = rel["fiscal_label"]
        content, src_url, status, ctype = self._load(rel)
        raw_id = ctx.rawstore.save(SOURCE_ID, f"release_{label.replace(' ', '_')}.html", content, url=src_url,
                                   http_status=status, content_type=ctype, reporting_period=label)
        out.raw_ids.append(raw_id)
        p = parse_release(content.decode("utf-8", errors="replace"))
        chk = out.checks.append
        chk(CheckResult(f"{label}: period_matches_settings", "fail", p["fiscal_label"] == label.upper(),
                        f"release says {p['fiscal_label']}, settings say {label}"))
        chk(CheckResult(f"{label}: currency_cad_thousands", "fail", p["currency_cad_thousands"],
                        "release states amounts in thousands of Canadian dollars" if p["currency_cad_thousands"]
                        else "the release does not state 'thousands of Canadian dollars'; values not trusted"))
        needed = ["retail", "digital", "us", "canada", "total_channel", "total_geo", "comparable"]
        missing = [n for n in needed if not p.get(n)]
        chk(CheckResult(f"{label}: all_rows_found", "fail", not missing,
                        "all required table rows found" if not missing else "rows not found: " + ", ".join(missing), len(missing)))
        if missing:
            return
        us, ca = p["us"][0], p["canada"][0]
        tg, tc = p["total_geo"][0], p["total_channel"][0]
        rt, dg = p["retail"][0], p["digital"][0]
        errs = []
        for i, nm in ((0, "current"), (1, "prior-year")):
            if abs(us[i] + ca[i] - tg[i]) > 1:
                errs.append(f"{nm} quarter: US + Canada = {us[i] + ca[i]:,.0f}, total = {tg[i]:,.0f}")
        chk(CheckResult(f"{label}: country_sum_equals_total", "fail", not errs,
                        "Canada + US equals net revenue (within 1 thousand)" if not errs else "; ".join(errs), len(errs)))
        errs = []
        for i, nm in ((0, "current"), (1, "prior-year")):
            if abs(rt[i] + dg[i] - tc[i]) > 1:
                errs.append(f"{nm} quarter: retail + digital = {rt[i] + dg[i]:,.0f}, total = {tc[i]:,.0f}")
        chk(CheckResult(f"{label}: channel_sum_equals_total", "fail", not errs,
                        "retail + digital equals net revenue (within 1 thousand)" if not errs else "; ".join(errs), len(errs)))
        errs = []
        for nm, (amts, pcts) in (("retail", p["retail"]), ("digital", p["digital"]), ("total", p["total_channel"])):
            computed = (amts[0] / amts[1] - 1) * 100 if amts[1] else float("nan")
            if not abs(computed - pcts[-1]) <= 0.15:
                errs.append(f"{nm}: reported {pcts[-1]:.1f}%, computed {computed:.1f}%")
        chk(CheckResult(f"{label}: reported_growth_matches_figures", "fail", not errs,
                        "reported growth % matches the percentage computed from the two figures" if not errs else "; ".join(errs), len(errs)))
        chk(CheckResult(f"{label}: net_revenue_totals_agree", "fail", tg[0] == tc[0] and tg[1] == tc[1],
                        "country table and channel table give the same total"))

        end = p["period_end"]
        prior = prior_label(label.upper())
        published = p["published"].isoformat() if p["published"] else None
        comp_cur, comp_prior = p["comparable"][1][0], p["comparable"][1][1]
        specs = [
            ("net_revenue_total", "All", "Total", tg[0], tg[1], "amt"),
            ("net_revenue_canada", "Canada", "Total", ca[0], ca[1], "amt"),
            ("net_revenue_us", "United States", "Total", us[0], us[1], "amt"),
            ("net_revenue_retail", "All", "Retail", rt[0], rt[1], "amt"),
            ("net_revenue_digital", "All", "Digital", dg[0], dg[1], "amt"),
            ("comparable_sales_growth_pct", "All", "Total", comp_cur, comp_prior, "pct"),
        ]
        for metric, geo, cat, cur, prv, kind in specs:
            for lab, val, is_prior in ((label.upper(), cur, False), (prior, prv, True)):
                pend = end - timedelta(days=364) if is_prior else end
                out.rows_read += 1
                out.records.append({
                    "source_id": SOURCE_ID, "series_key": f"aritzia|{metric}", "series_label": f"Aritzia {metric.replace('_', ' ')}",
                    "geography": geo, "category": cat, "metric": metric, "period_type": "quarter", "period_key": lab,
                    "period_start": (pend - timedelta(days=90)).isoformat(), "period_end": pend.isoformat(),
                    "value": val, "unit": "CAD" if kind == "amt" else "percent",
                    "scalar_factor": 1000 if kind == "amt" else 1, "currency": "CAD" if kind == "amt" else None,
                    "value_in_base_units": val * 1000 if kind == "amt" else None,
                    "evidence_tier": "S2", "is_sales_evidence": True, "status_code": None, "revision_flag": "",
                    "quality_flags": "comparative_in_later_release;period_dates_derived" if is_prior else "",
                    "release_time": published, "source_url": src_url if src_url.startswith("http") else rel.get("url", src_url),
                    "raw_file_id": raw_id,
                    "extra": {"fiscal_label": lab, "from_release": label.upper(), "as_comparative": is_prior,
                              "company_fiscal_quarter_end_reported": end.isoformat()},
                })
