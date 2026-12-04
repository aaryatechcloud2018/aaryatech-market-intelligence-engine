import copy
from pathlib import Path

import pytest
import yaml

from public_data_engine.settings import EXAMPLE_CONFIG, Settings
from tests.public_data_engine.fakes import ARITZIA_URL, FakeSession, Resp, aritzia_html, statcan_routes


@pytest.fixture
def base_settings():
    data = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    data["http"]["retries"] = 2
    data["http"]["backoff_seconds"] = 0
    data["sources"]["google_trends"]["enabled"] = False
    data["sources"]["aritzia"]["releases"] = [{"fiscal_label": "Q2 2027", "url": ARITZIA_URL, "local_file": None}]
    return Settings(data=data, source_path=Path("test-settings.yaml"))


@pytest.fixture
def routes():
    r = statcan_routes()
    r[ARITZIA_URL] = Resp(200, aritzia_html(), "text/html")
    return r


@pytest.fixture
def data_root(tmp_path):
    return tmp_path / "public_data"
