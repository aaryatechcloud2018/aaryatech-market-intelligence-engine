"""Connector base class and the shared run context."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from public_data_engine.http_client import HttpClient
from public_data_engine.models import ConnectorOutput
from public_data_engine.rawstore import RawStore
from public_data_engine.settings import Paths, Settings


@dataclass
class Context:
    settings: Settings
    paths: Paths
    conn: sqlite3.Connection
    run_id: str
    http: HttpClient
    rawstore: RawStore
    collected_at: str = ""

    def __post_init__(self) -> None:
        if not self.collected_at:
            self.collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    @property
    def period_start(self) -> str:
        return str(self.settings.data["period"]["start"])

    @property
    def period_end(self) -> str | None:
        end = self.settings.data["period"].get("end")
        return str(end) if end else None


class BaseConnector:
    """One source. ``extract`` retrieves, stores the original, parses and validates.

    A connector never writes observations itself; the runner does, and only when
    no blocking check has failed. Raising an exception marks only this source as failed.
    """

    source_id: str = ""

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.cfg: dict[str, Any] = ctx.settings.source(self.source_id)

    def extract(self) -> ConnectorOutput:  # pragma: no cover - interface
        raise NotImplementedError
