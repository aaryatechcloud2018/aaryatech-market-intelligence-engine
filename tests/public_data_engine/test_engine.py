import copy
import sqlite3

import pytest

from public_data_engine.connectors.aritzia import parse_release
from public_data_engine.connectors.google_trends import build_batches, parse_trends_csv, plan
from public_data_engine.http_client import FetchError, HttpClient
from public_data_engine.runner import run_extraction
from public_data_engine.settings import ConfigError, apply_overrides, validate_settings
from tests.public_data_engine.fakes import ARITZIA_URL, FakeSession, Resp, aritzia_html, statcan_routes, trends_csv


def run(settings, routes, root, run_id, only=None):
    return run_extraction(settings, only=only, data_root=root, session=FakeSession(routes), run_id=run_id)


def db(root):
    c = sqlite3.connect(root / "database" / "public_data.db")
    c.row_factory = sqlite3.Row
    return c


# ---------------- StatCan ----------------
def test_statcan_first_run_writes_all_months_and_files(base_settings, routes, data_root):
    r = run(base_settings, routes, data_root, "r1", only=["statcan"])
    s = r["sources"]["statcan"]
    assert s["status"] == "ok_with_warnings"          # mixed release vintage warning is expected
    assert s["read"] == s["new"] == 44 and s["revised"] == 0
    assert (data_root / "clean" / "statcan_retail_commodity_sales.csv").exists()
    assert (data_root / "unified" / "observations_current.csv").exists()
    assert (data_root / "reports" / "data_quality_r1.md").exists()
    assert len(list((data_root / "raw" / "statcan").rglob("*.json"))) == 3
    row = db(data_root).execute("SELECT * FROM observations WHERE period_key='2023-01'").fetchone()
    assert row["value_in_base_units"] == row["value"] * 1000 and row["is_sales_evidence"] == 1


def test_rerun_creates_no_duplicates(base_settings, routes, data_root):
    run(base_settings, routes, data_root, "r1", only=["statcan"])
    r2 = run(base_settings, routes, data_root, "r2", only=["statcan"])
    s = r2["sources"]["statcan"]
    assert (s["new"], s["unchanged"], s["revised"]) == (0, 44, 0)
    assert db(data_root).execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 44
    # identical downloads are recognised, not rewritten
    assert db(data_root).execute("SELECT COUNT(*) FROM raw_files WHERE duplicate_of IS NOT NULL").fetchone()[0] == 3


def test_revised_value_is_versioned_and_logged(base_settings, data_root):
    run(base_settings, statcan_routes(), data_root, "r1", only=["statcan"])
    r2 = run(base_settings, statcan_routes(bump={"2024-03": 7}), data_root, "r2", only=["statcan"])
    assert r2["sources"]["statcan"]["revised"] == 1
    c = db(data_root)
    rev = c.execute("SELECT * FROM revisions").fetchall()
    assert len(rev) == 1 and rev[0]["period_key"] == "2024-03" and rev[0]["new_value"] - rev[0]["old_value"] == 7
    assert c.execute("SELECT COUNT(*) FROM observations WHERE period_key='2024-03'").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM observations WHERE period_key='2024-03' AND is_current=1").fetchone()[0] == 1


def test_new_month_is_added_without_touching_history(base_settings, data_root):
    run(base_settings, statcan_routes(last="2026-07"), data_root, "r1", only=["statcan"])
    r2 = run(base_settings, statcan_routes(last="2026-08"), data_root, "r2", only=["statcan"])
    s = r2["sources"]["statcan"]
    assert (s["new"], s["unchanged"]) == (1, 43)


def test_other_period_needs_no_code_change(base_settings, routes, data_root):
    s = apply_overrides(base_settings, "2025-01", "2025-12")
    r = run(s, routes, data_root, "r1", only=["statcan"])
    assert r["sources"]["statcan"]["read"] == 12


def test_unknown_commodity_code_fails_clearly(base_settings, routes, data_root):
    base_settings.data["sources"]["statcan"]["series"][0]["commodity_code"] = "999999"
    r = run(base_settings, routes, data_root, "r1", only=["statcan"])
    s = r["sources"]["statcan"]
    assert s["status"] == "validation_failed" and "not found" in s["error"]
    assert db(data_root).execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 0


# ---------------- isolation ----------------
def test_one_source_failing_does_not_stop_the_others(base_settings, routes, data_root):
    routes = dict(routes)
    routes["getCubeMetadata"] = Resp(503, b"down")
    r = run(base_settings, routes, data_root, "r1")
    assert r["sources"]["statcan"]["status"] == "failed"
    assert r["sources"]["aritzia"]["status"] == "ok"
    assert r["verdict"] == "FAILED"
    assert "failed" in (data_root / "reports" / "data_quality_r1.md").read_text(encoding="utf-8").lower()


def test_http_retries_then_gives_up():
    calls = []

    class S:
        def request(self, *a, **k):
            calls.append(1)
            return Resp(503, b"")
    with pytest.raises(FetchError):
        HttpClient({"retries": 3}, session=S(), sleep=lambda s: None).get("https://x.test/a")
    assert len(calls) == 3


def test_http_does_not_retry_403():
    calls = []

    class S:
        def request(self, *a, **k):
            calls.append(1)
            return Resp(403, b"")
    with pytest.raises(FetchError):
        HttpClient({"retries": 4}, session=S(), sleep=lambda s: None).get("https://x.test/a")
    assert len(calls) == 1


# ---------------- Aritzia ----------------
def test_aritzia_parses_and_stores_current_and_prior_quarters(base_settings, routes, data_root):
    r = run(base_settings, routes, data_root, "r1", only=["aritzia"])
    assert r["sources"]["aritzia"]["status"] == "ok"
    c = db(data_root)
    got = {(x["metric"], x["period_key"]): x["value"] for x in c.execute("SELECT metric, period_key, value FROM observations")}
    assert got[("net_revenue_us", "Q2 2027")] == 400_000 and got[("net_revenue_us", "Q2 2026")] == 280_000
    assert got[("net_revenue_total", "Q2 2027")] == 1_000_000
    assert r["sources"]["aritzia"]["new"] == 12


def test_aritzia_blocks_inconsistent_figures(base_settings, routes, data_root):
    routes = dict(routes)
    routes[ARITZIA_URL] = Resp(200, aritzia_html(total_geo_cur=999_000), "text/html")
    r = run(base_settings, routes, data_root, "r1", only=["aritzia"])
    assert r["sources"]["aritzia"]["status"] == "validation_failed"
    assert db(data_root).execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 0
    assert list((data_root / "raw" / "aritzia").rglob("*.html"))     # original still kept


def test_aritzia_wrong_period_label_blocks(base_settings, routes, data_root):
    base_settings.data["sources"]["aritzia"]["releases"][0]["fiscal_label"] = "Q3 2027"
    r = run(base_settings, routes, data_root, "r1", only=["aritzia"])
    assert r["sources"]["aritzia"]["status"] == "validation_failed"


def test_parse_release_basics():
    p = parse_release(aritzia_html().decode())
    assert p["fiscal_label"] == "Q2 2027" and p["currency_cad_thousands"] and p["us"][0][:2] == [400_000, 280_000]


# ---------------- Google Trends ----------------
def test_trends_parser_reads_documented_layout():
    kind, rows, terms = parse_trends_csv(trends_csv().decode())
    assert kind == "month" and terms == ["winter coat", "sweater"] and len(rows) == 24


def test_trends_empty_inbox_is_a_clear_failure(base_settings, routes, data_root):
    base_settings.data["sources"]["google_trends"]["enabled"] = True
    r = run(base_settings, routes, data_root, "r1", only=["google_trends"])
    assert r["sources"]["google_trends"]["status"] == "validation_failed"


def test_trends_reads_exported_file_and_marks_it_as_not_sales(base_settings, routes, data_root):
    base_settings.data["sources"]["google_trends"].update(
        enabled=True, terms=["winter coat", "sweater"],
        geographies=[{"code": "CA", "label": "Canada", "enabled": True}])
    base_settings.data["period"]["end"] = "2023-12"
    inbox = data_root / "inbox" / "google_trends"
    inbox.mkdir(parents=True)
    (inbox / "canada_batch1.csv").write_bytes(trends_csv())
    r = run(base_settings, routes, data_root, "r1", only=["google_trends"])
    assert r["sources"]["google_trends"]["status"] in ("ok", "ok_with_warnings"), r["sources"]["google_trends"]
    c = db(data_root)
    assert c.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 24
    assert c.execute("SELECT COUNT(*) FROM observations WHERE is_sales_evidence=1").fetchone()[0] == 0
    r2 = run(base_settings, routes, data_root, "r2", only=["google_trends"])
    assert r2["sources"]["google_trends"]["new"] == 0


def test_trends_plan_lists_batches_of_five():
    cfg = {"terms": [f"t{i}" for i in range(8)], "batch_size": 5, "anchor_term": None,
           "geographies": [{"code": "CA", "label": "Canada", "enabled": True}]}
    assert [len(b) for b in build_batches(cfg)] == [5, 3]
    assert plan(cfg, "2023-01", None)[0]["url"].startswith("https://trends.google.com/")


# ---------------- settings ----------------
def test_settings_problems_are_readable(base_settings):
    s = apply_overrides(base_settings, "2023/01", None)
    assert any("period.start" in p for p in validate_settings(s))
    with pytest.raises(ConfigError):
        run_extraction(s, data_root=None)


def test_example_settings_contain_no_secrets():
    from public_data_engine.settings import EXAMPLE_CONFIG
    t = EXAMPLE_CONFIG.read_text(encoding="utf-8").lower()
    assert not any(w in t for w in ("api_key", "apikey", "password", "secret", "token"))
