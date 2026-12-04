"""TEST-ONLY stand-ins for the websites. Every number here is SYNTHETIC, invented for tests.

They follow the documented response layouts (Statistics Canada Web Data Service JSON,
Google Trends CSV export, a press-release table) so the connectors' logic can be tested
offline. They are NOT real data and must never be reported as such.
"""

from __future__ import annotations

import json

SC = "https://www150.statcan.gc.ca/t1/wds/rest/"
ARITZIA_URL = "https://example.test/aritzia-q2-2027.html"


class Resp:
    def __init__(self, status=200, content=b"", ctype="application/json"):
        self.status_code, self.content, self.headers = status, content, {"Content-Type": ctype}


class FakeSession:
    """Routes by URL. ``routes`` maps a URL substring to a Resp, a callable, or an exception."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def request(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append((method, url))
        for key, target in self.routes.items():
            if key in url:
                if isinstance(target, Exception):
                    raise target
                return target(json) if callable(target) else target
        return Resp(404, b"not found")


def months(start="2023-01", end="2026-08", last=None):
    end = last or end
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    while (y, m) <= (ey, em):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m == 13:
            y, m = y + 1, 1


def statcan_routes(bump: dict[str, float] | None = None, last="2026-08"):
    bump = bump or {}
    meta = [{"status": "SUCCESS", "object": {
        "productId": 20100080, "cubeTitleEn": "TEST FIXTURE retail commodity table",
        "cubeStartDate": "2023-01-01", "cubeEndDate": f"{last}-01", "releaseTime": "2026-11-06T08:30",
        "dimension": [
            {"dimensionPositionId": 1, "dimensionNameEn": "Geography",
             "member": [{"memberId": 1, "classificationCode": "11124", "memberNameEn": "Canada"}]},
            {"dimensionPositionId": 2, "dimensionNameEn": "Commodity",
             "member": [{"memberId": 52, "classificationCode": "561212", "memberNameEn": "Women's clothing at retail"},
                        {"memberId": 60, "classificationCode": "56124", "memberNameEn": "Footwear at retail"}]}]}}]
    info = [{"status": "SUCCESS", "object": {"vectorId": 111, "scalarFactorCode": 3,
                                              "SeriesTitleEn": "TEST FIXTURE women's clothing", "memberUomCode": 81}}]

    def data(body):
        pts = []
        for i, mth in enumerate(months(last=last)):
            vintage = "2024-07-08T08:30" if mth < "2024-01" else "2026-07-08T08:30"
            pts.append({"refPer": f"{mth}-01", "value": str(1000 + i * 10 + bump.get(mth, 0)), "decimals": 1,
                        "scalarFactorCode": 3, "symbolCode": 0, "statusCode": 0, "securityLevelCode": 0,
                        "releaseTime": vintage, "frequencyCode": 6})
        n = body[0]["latestN"]
        return Resp(200, json.dumps([{"status": "SUCCESS", "object": {
            "vectorId": 111, "coordinate": "1.52.0.0.0.0.0.0.0.0", "vectorDataPoint": pts[-n:]}}]).encode())

    return {"getCubeMetadata": Resp(200, json.dumps(meta).encode()),
            "getSeriesInfoFromCubePidCoord": Resp(200, json.dumps(info).encode()),
            "getDataFromVectorsAndLatestNPeriods": data}


def aritzia_html(total_geo_cur=1_000_000, quarter="second", label="Q2 2027"):
    def row(*cells):
        return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
    return f"""<html><body><p>Oct. 8, 2026 /CNW/ - TEST FIXTURE. financial results for the {quarter} quarter ended
    Aug. 30, 2026 ("{label}"). Amounts are in thousands of Canadian dollars.</p>
    <table>
    {row("Retail net revenue", "$", "600,000", "$", "500,000", "20.0%")}
    {row("Digital net revenue", "$", "400,000", "$", "300,000", "33.3%")}
    {row("Net revenue", "$", "1,000,000", "$", "800,000", "25.0%")}
    </table><table>
    {row("United States net revenue", "$", "400,000", "$", "280,000", "$", "700,000", "$", "500,000", "42.9%")}
    {row("Canada net revenue", "$", "600,000", "$", "520,000", "$", "1,100,000", "$", "1,000,000", "15.4%")}
    {row("Net revenue", "$", f"{total_geo_cur:,}", "$", "800,000", "$", "1,800,000", "$", "1,500,000", "20.0%")}
    {row("Comparable sales growth", "12.0%", "8.0%", "11.0%", "7.0%")}
    </table></body></html>""".encode()


def trends_csv(terms=("winter coat", "sweater"), geo="Canada", start="2023-01", n=12, peak_term=None):
    peak_term = peak_term or terms[0]
    lines = ["Category: All categories", "", "Month," + ",".join(f"{t}: ({geo})" for t in terms)]
    for i, mth in enumerate(months(start, f"{start[:4]}-{n:02d}")):
        vals = [100 if (t == peak_term and i == 0) else 20 + i for t in terms]
        lines.append(f"{mth}," + ",".join(str(v) for v in vals))
    return ("\n".join(lines) + "\n").encode()
