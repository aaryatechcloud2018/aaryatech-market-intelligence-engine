"""HTTP access with retries and back-off.

Retries network errors, HTTP 429, 5xx, and 409 (Statistics Canada returns 409
for tables locked between midnight and 08:30 Eastern). Other 4xx errors fail
immediately because retrying will not help. The session is injectable so the
engine can be tested without a network.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from public_data_engine.logging_setup import get_logger

RETRY_STATUSES = {409, 429} | set(range(500, 600))


class FetchError(Exception):
    """Raised when a request still fails after all retries."""


@dataclass
class HttpResult:
    url: str
    status: int
    content: bytes
    content_type: str
    attempts: int


class HttpClient:
    def __init__(self, http_cfg: dict[str, Any] | None = None, session: Any = None,
                 sleep: Callable[[float], None] = time.sleep):
        cfg = http_cfg or {}
        self.retries = int(cfg.get("retries", 4))
        self.backoff = float(cfg.get("backoff_seconds", 2))
        self.timeout = float(cfg.get("timeout_seconds", 60))
        self.user_agent = cfg.get("user_agent", "AaryatechPublicDataEngine/1.0")
        self._sleep = sleep
        if session is None:
            import requests
            session = requests.Session()
        self.session = session

    def request(self, method: str, url: str, *, json_body: Any = None, source_id: str | None = None) -> HttpResult:
        log = get_logger(source_id)
        headers = {"User-Agent": self.user_agent, "Accept": "*/*"}
        last_problem = "unknown error"
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.session.request(method, url, json=json_body, headers=headers, timeout=self.timeout)
            except Exception as exc:  # network-level failure
                last_problem = f"{type(exc).__name__}: {exc}"
                log.warning("Attempt %d/%d failed for %s: %s", attempt, self.retries, url, last_problem)
            else:
                status = int(resp.status_code)
                if status < 400:
                    return HttpResult(url=url, status=status, content=resp.content,
                                      content_type=str(resp.headers.get("Content-Type", "")), attempts=attempt)
                last_problem = f"HTTP {status}"
                if status not in RETRY_STATUSES:
                    raise FetchError(f"{method} {url} failed with HTTP {status} (not retried).")
                log.warning("Attempt %d/%d got HTTP %d for %s", attempt, self.retries, status, url)
            if attempt < self.retries:
                self._sleep(self.backoff * (2 ** (attempt - 1)))
        raise FetchError(f"{method} {url} failed after {self.retries} attempts ({last_problem}).")

    def get(self, url: str, source_id: str | None = None) -> HttpResult:
        return self.request("GET", url, source_id=source_id)

    def post_json(self, url: str, body: Any, source_id: str | None = None) -> HttpResult:
        return self.request("POST", url, json_body=body, source_id=source_id)
