"""Configuration loading and paths.

All user-adjustable parameters live in ``public_data_engine/config/settings.yaml``
(created by copying ``settings.example.yaml``). Paths for generated data are
defined once here.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
CONFIG_DIR = PACKAGE_DIR / "config"
EXAMPLE_CONFIG = CONFIG_DIR / "settings.example.yaml"
USER_CONFIG = CONFIG_DIR / "settings.yaml"

KNOWN_SOURCES = ("statcan", "google_trends", "aritzia")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class ConfigError(Exception):
    """Raised when the settings file is missing or invalid."""


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def inbox_trends(self) -> Path:
        return self.root / "inbox" / "google_trends"

    @property
    def inbox_aritzia(self) -> Path:
        return self.root / "inbox" / "aritzia"

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def clean(self) -> Path:
        return self.root / "clean"

    @property
    def unified(self) -> Path:
        return self.root / "unified"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    @property
    def registry(self) -> Path:
        return self.root / "registry"

    @property
    def database_dir(self) -> Path:
        return self.root / "database"

    @property
    def db_file(self) -> Path:
        return self.database_dir / "public_data.db"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def make_all(self) -> None:
        for p in (self.inbox_trends, self.inbox_aritzia, self.raw, self.clean,
                  self.unified, self.reports, self.registry, self.database_dir, self.logs):
            p.mkdir(parents=True, exist_ok=True)


def default_data_root() -> Path:
    env = os.getenv("PDE_DATA_ROOT")
    return Path(env) if env else PROJECT_ROOT / "public_data"


@dataclass
class Settings:
    data: dict[str, Any]
    source_path: Path

    @property
    def config_json(self) -> str:
        return json.dumps(self.data, sort_keys=True, default=str)

    @property
    def config_hash(self) -> str:
        return hashlib.sha256(self.config_json.encode("utf-8")).hexdigest()[:16]

    def source(self, source_id: str) -> dict[str, Any]:
        return self.data.get("sources", {}).get(source_id, {})

    def enabled_sources(self) -> list[str]:
        return [s for s in KNOWN_SOURCES if self.source(s).get("enabled", False)]


def load_settings(path: Path | str | None = None) -> Settings:
    """Load settings from ``path``, else settings.yaml, else the committed example."""
    if path is not None:
        cfg_path = Path(path)
    elif USER_CONFIG.exists():
        cfg_path = USER_CONFIG
    else:
        cfg_path = EXAMPLE_CONFIG
    if not cfg_path.exists():
        raise ConfigError(f"Settings file not found: {cfg_path}")
    try:
        with cfg_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Settings file is not valid YAML ({cfg_path}): {exc}") from exc
    return Settings(data=data, source_path=cfg_path)


def apply_overrides(settings: Settings, start: str | None, end: str | None) -> Settings:
    data = copy.deepcopy(settings.data)
    period = data.setdefault("period", {})
    if start:
        period["start"] = start
    if end:
        period["end"] = end
    return Settings(data=data, source_path=settings.source_path)


def validate_settings(settings: Settings) -> list[str]:
    """Return a list of human-readable problems (empty list means OK)."""
    problems: list[str] = []
    d = settings.data
    period = d.get("period", {}) or {}
    start, end = period.get("start"), period.get("end")
    if not start or not _MONTH_RE.match(str(start)):
        problems.append("period.start must look like 2023-01 (year-month).")
    if end is not None and not _MONTH_RE.match(str(end)):
        problems.append("period.end must look like 2026-08 or be left empty (null) for 'latest'.")
    if start and end and _MONTH_RE.match(str(start)) and _MONTH_RE.match(str(end)) and str(end) < str(start):
        problems.append("period.end is earlier than period.start.")
    sources = d.get("sources", {}) or {}
    for name in sources:
        if name not in KNOWN_SOURCES:
            problems.append(f"Unknown source '{name}'. Known sources: {', '.join(KNOWN_SOURCES)}.")
    if not any((sources.get(s) or {}).get("enabled") for s in KNOWN_SOURCES):
        problems.append("No source is enabled in the settings.")
    sc = sources.get("statcan") or {}
    if sc.get("enabled"):
        if not sc.get("product_id"):
            problems.append("sources.statcan.product_id is missing.")
        if not sc.get("series"):
            problems.append("sources.statcan.series is empty.")
        for s in sc.get("series") or []:
            if not s.get("key") or not s.get("commodity_code"):
                problems.append("Each statcan series needs 'key' and 'commodity_code'.")
    gt = sources.get("google_trends") or {}
    if gt.get("enabled"):
        if not gt.get("terms"):
            problems.append("sources.google_trends.terms is empty.")
        if not [g for g in gt.get("geographies") or [] if g.get("enabled", True)]:
            problems.append("sources.google_trends needs at least one enabled geography.")
    ar = sources.get("aritzia") or {}
    if ar.get("enabled") and not ar.get("releases"):
        problems.append("sources.aritzia.releases is empty.")
    return problems
