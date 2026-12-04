"""Source registry: what each source is, how it is accessed, its licence note and evidence tier."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

SOURCES = {
    "statcan": {
        "name": "Statistics Canada, Retail Commodity Survey (table 20-10-0080-01)",
        "publisher": "Statistics Canada",
        "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=2010008001",
        "access_method": "Official Web Data Service REST API (automatic)",
        "licence_note": "Statistics Canada Open Licence: commercial use permitted with the required attribution "
                        "(Adapted from Statistics Canada, <product>, <reference date>) and non-endorsement notice.",
        "evidence_tier": "S3", "is_sales_evidence": 1,
        "status_note": "National monthly commodity sales, unadjusted, NAPCS 2022 from January 2023.",
    },
    "google_trends": {
        "name": "Google Trends (manual CSV export)",
        "publisher": "Google",
        "url": "https://trends.google.com/trends/",
        "access_method": "CSV exported by hand from the Trends website into the inbox folder",
        "licence_note": "Google states Trends information may be used subject to the Google Terms of Service, "
                        "with attribution ('Data source: Google Trends'). Not legal advice; have commercial use checked.",
        "evidence_tier": "proxy", "is_sales_evidence": 0,
        "status_note": "Relative search interest index (0 to 100), a sample. Never sales.",
    },
    "aritzia": {
        "name": "Aritzia quarterly financial results (press releases)",
        "publisher": "Aritzia Inc. (TSX: ATZ)",
        "url": "https://www.newswire.ca/news-releases/aritzia-reports-second-quarter-fiscal-2027-financial-results-822612634.html",
        "access_method": "Press release HTML downloaded from the URL in the settings (or a saved copy in the inbox)",
        "licence_note": "Company-published figures: cite facts with attribution; do not copy text or charts. "
                        "Have the use checked before sending externally.",
        "evidence_tier": "S2", "is_sales_evidence": 1,
        "status_note": "Net revenue in CAD thousands by country and channel, brand-wide, quarterly, company fiscal calendar.",
    },
}


def register_sources(conn: sqlite3.Connection) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for sid, s in SOURCES.items():
        conn.execute(
            "INSERT INTO source_registry (source_id, name, publisher, url, access_method, licence_note, evidence_tier,"
            " is_sales_evidence, status_note, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET"
            " name=excluded.name, publisher=excluded.publisher, url=excluded.url, access_method=excluded.access_method,"
            " licence_note=excluded.licence_note, evidence_tier=excluded.evidence_tier,"
            " is_sales_evidence=excluded.is_sales_evidence, status_note=excluded.status_note, updated_at=excluded.updated_at",
            (sid, s["name"], s["publisher"], s["url"], s["access_method"], s["licence_note"], s["evidence_tier"],
             s["is_sales_evidence"], s["status_note"], now))
    conn.commit()
