"""Shared record layout and small helpers used by every connector."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

# Columns of the standardised output, in order.
STANDARD_COLUMNS = [
    "source_id", "series_key", "series_label", "geography", "category", "metric",
    "period_type", "period_key", "period_start", "period_end",
    "value", "unit", "scalar_factor", "currency", "value_in_base_units",
    "evidence_tier", "is_sales_evidence", "status_code", "revision_flag", "quality_flags",
    "release_time", "collected_at", "run_id", "version_no", "is_current",
    "first_seen_run", "last_seen_run", "raw_file_id", "source_url",
]

IDENTITY_FIELDS = ("source_id", "series_key", "period_type", "period_key")

SCALAR_FACTOR = {0: 1, 1: 10, 2: 100, 3: 1_000, 4: 10_000, 5: 100_000, 6: 1_000_000,
                 7: 10_000_000, 8: 100_000_000, 9: 1_000_000_000}


def is_number(x: Any) -> bool:
    try:
        return x is not None and not isinstance(x, bool) and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def content_hash(rec: dict[str, Any]) -> str:
    """Fingerprint of the parts of a record that count as a change when they differ."""
    payload = json.dumps([
        None if rec.get("value") is None else round(float(rec["value"]), 6),
        rec.get("status_code"), rec.get("revision_flag"),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class CheckResult:
    name: str
    severity: str          # 'fail' blocks writing the source's data; 'warn' and 'info' do not
    passed: bool
    detail: str = ""
    n_affected: int = 0


@dataclass
class ConnectorOutput:
    records: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    raw_ids: list[int] = field(default_factory=list)
    rows_read: int = 0
    notes: list[str] = field(default_factory=list)

    def blocking_failures(self) -> list[CheckResult]:
        return [c for c in self.checks if c.severity == "fail" and not c.passed]
