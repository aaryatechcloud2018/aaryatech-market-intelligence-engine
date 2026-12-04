"""Original-file storage.

Every response or file is saved byte-for-byte under ``public_data/raw/<source>/<date>/``
with its SHA-256, source URL and collection time recorded in the database.
Identical content already stored is not written twice: the new record points
at the earlier copy (``duplicate_of``).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from public_data_engine.logging_setup import get_logger


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "file"


class RawStore:
    def __init__(self, raw_dir: Path, conn: sqlite3.Connection, run_id: str):
        self.raw_dir, self.conn, self.run_id = Path(raw_dir), conn, run_id

    def save(self, source_id: str, name: str, content: bytes, *, url: str, http_status: int | None = None,
             content_type: str | None = None, reporting_period: str | None = None, notes: str | None = None) -> int:
        sha = hashlib.sha256(content).hexdigest()
        now = datetime.now(timezone.utc)
        row = self.conn.execute(
            "SELECT raw_id, path FROM raw_files WHERE source_id=? AND name=? AND sha256=? AND duplicate_of IS NULL "
            "ORDER BY raw_id LIMIT 1", (source_id, name, sha)).fetchone()
        if row and Path(row["path"]).exists():
            duplicate_of, path = row["raw_id"], row["path"]
            get_logger(source_id).info("Raw file '%s' is identical to an earlier download (raw_id %s); not stored again.",
                                        name, duplicate_of)
        else:
            duplicate_of = None
            folder = self.raw_dir / source_id / now.strftime("%Y-%m-%d")
            folder.mkdir(parents=True, exist_ok=True)
            file_path = folder / f"{self.run_id}__{_safe(name)}"
            file_path.write_bytes(content)
            path = str(file_path)
        cur = self.conn.execute(
            "INSERT INTO raw_files (run_id, source_id, name, source_url, collected_at, path, sha256, bytes, http_status,"
            " content_type, reporting_period, duplicate_of, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.run_id, source_id, name, url, now.isoformat(timespec="seconds"), path, sha, len(content),
             http_status, content_type, reporting_period, duplicate_of, notes))
        self.conn.commit()
        return int(cur.lastrowid)
