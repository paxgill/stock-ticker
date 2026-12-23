from datetime import date

import pytest

from pgstock import fundamentals as fund
from pgstock import news


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


def fake_get(monkeypatch, table, module=fund):
    """Answers requests.get from {part of the url: data}"""
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers))
        for part, data in table.items():
            if part in url:
                return data if isinstance(data, Reply) else Reply(data)
        return Reply(None, 404)
    monkeypatch.setattr(module.requests, "get", get)
    return calls


QUARTERS = ["2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31"]


def fmp(n=5):
    return {"income-statement": [{"date": d, "revenue": 120 - 5 * i, "netIncome": 20 - i, "grossProfit": 60, "operatingIncome": 30}
                                 for i, d in enumerate(QUARTERS[:n])],
            "cash-flow-statement": [{"date": d, "freeCashFlow": 9} for d in QUARTERS[:n]],
            "ratios-ttm": [{"priceToEarningsRatioTTM": 21.5, "netProfitMarginTTM": 0.2}]}


# FMP
def test_fmp_with_five_quarters(make_app, monkeypatch):
    app = make_app(FMP_API_KEY="k")
    calls = fake_get(monkeypatch, fmp())
    f = app.test_client().get("/api/chart/AAPL").json["fundamentals"]           # used to be a 500
    assert f["data_source"] == "fmp" and f["revenue_growth"] == pytest.approx(0.2) and f["fcf_positive"] is True
    assert f["revenue_3q_growth"] is True and f["profit_margins"] == 0.2
    url, params, headers = calls[0]
    assert "/stable/income-statement" in url and params["symbol"] == "AAPL"
    assert headers["apikey"] == "k" and "apikey" not in params


def test_fmp_with_four_quarters_has_no_yearly_growth(make_app, monkeypatch):
    fake_get(monkeypatch, fmp(4))
    with make_app(FMP_API_KEY="k").app_context():
        assert fund.fmp_summary("AAPL")["revenue_growth"] is None


def test_fmp_saying_no_leaves_yahoo_as_the_source(make_app, monkeypatch):
    calls = fake_get(monkeypatch, {"income": Reply({}, 402), "cash": Reply({}, 402), "ratios": Reply({}, 402)})
    c = make_app(FMP_API_KEY="k").test_client()
    f = c.get("/api/chart/KO").json["fundamentals"]
    assert f["data_source"] == "yfinance" and f["revenue_growth"] == 0.06
    n = len(calls)
    c.get("/api/chart/KO")
    assert len(calls) == n                          # don't waste the free calls on asking again


def test_dividend_yield_is_a_fraction_either_way():
    assert fund.dividend_yield({"dividendRate": 1.0, "regularMarketPrice": 200, "dividendYield": 0.5}) == 0.005
    assert fund.dividend_yield({"dividendYield": 0.5, "trailingAnnualDividendYield": 0.0049}) == 0.0049
    assert fund.dividend_yield({}) is None


# SEC
def fact(start, end, val, filed="2026-02-01"):
    return {"start": start, "end": end, "val": val, "filed": filed}


FACTS = {"facts": {"us-gaap": {
    "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
        fact("2024-01-01", "2024-03-31", 90, "2024-05-01"), fact("2024-01-01", "2024-03-31", 100, "2025-05-01"),
        fact("2024-04-01", "2024-06-30", 100), fact("2024-07-01", "2024-09-30", 100), fact("2024-01-01", "2024-12-31", 420),
        fact("2025-01-01", "2025-03-31", 110)]}},
    "NetIncomeLoss": {"units": {"USD": [fact("2025-01-01", "2025-03-31", 11)]}},
    "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [
        fact("2025-01-01", "2025-03-31", 30), fact("2025-01-01", "2025-06-30", 70), fact("2025-01-01", "2025-09-30", 90)]}},
    "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [
        fact("2025-01-01", "2025-03-31", 5), fact("2025-01-01", "2025-06-30", 15)]}}}}}
TICKERS = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}, "1": {"cik_str": 1067983, "ticker": "BRK-B"}}
RECENT = {"filings": {"recent": {"form": ["4", "8-K", "10-K/A"], "filingDate": ["2026-01-03", "2026-01-02", "2026-01-01"],
                                 "accessionNumber": ["0-0-1", "0000320193-26-000002", "0000320193-26-000001"],
                                 "primaryDocument": ["x.xml", "a8k.htm", "k.htm"]}}}


@pytest.fixture
def sec(make_app, monkeypatch):
    monkeypatch.setattr(fund.market, "today_et", lambda: date(2025, 6, 30))       # the reports above are the newest
    calls = fake_get(monkeypatch, {"company_tickers": TICKERS, "companyfacts": FACTS, "submissions": RECENT})
    client = make_app(SEC_USER_AGENT="Test test@example.com").test_client()
    return client, calls


def test_sec_fundamentals(sec):
    client, calls = sec
    f = client.get("/api/fundamentals/AAPL").json
    assert f["source"] == "sec" and f["as_of"] == "2025-03-31"
    revenue = {r["end"]: r for r in f["revenue"]}
    assert revenue["2024-03-31"]["value"] == 100          # the newer filing wins
    assert revenue["2024-12-31"]["value"] == 120          # Q4 is the year minus the other three
    assert revenue["2025-03-31"]["yoy"] == 10 and revenue["2024-06-30"]["yoy"] is None
    assert [(r["end"], r["value"]) for r in f["fcf"]] == [("2025-03-31", 25), ("2025-06-30", 30)]       # year to date, split up
    assert calls[0][2]["User-Agent"] == "Test test@example.com"
    assert "CIK0000320193" in calls[1][0]
    n = len(calls)
    client.get("/api/fundamentals/AAPL")
    assert len(calls) == n


def test_sec_filings(sec):
    r = sec[0].get("/api/filings/AAPL").json
    assert r["enabled"] and [f["form"] for f in r["filings"]] == ["8-K", "10-K/A"]
    assert r["filings"][0]["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000002/a8k.htm"
    assert sec[0].get("/api/filings/SPY").json["reason"] == "The SEC doesn't list this ticker."


def test_filings_need_a_contact(client):
    r = client.get("/api/filings/AAPL").json
    assert r["enabled"] is False and "SEC_USER_AGENT" in r["reason"] and r["filings"] == []


def test_yahoo_fallback(client):
    f = client.get("/api/fundamentals/AAPL").json
    assert f["source"] == "yfinance" and len(f["revenue"]) == 6 and f["revenue"][-1]["yoy"] == pytest.approx(7.8, abs=0.1)
    assert [r["end"] for r in f["revenue"]] == sorted(r["end"] for r in f["revenue"])
    assert f["margins"]["net"] and f["fcf"]
    none = client.get("/api/fundamentals/SPY").json
    assert none["source"] is None and none["reason"]


# News
def test_news(client, make_app, monkeypatch):
    assert client.get("/api/news/AAPL").json == {"no_key": True, "articles": []}
    items = [{"headline": "Apple beats, shares rally", "url": "https://x.com/a", "datetime": 1, "source": "S"},
             {"headline": "bad link", "url": "javascript:alert(1)", "datetime": 1}]
    calls = fake_get(monkeypatch, {"company-news": items}, news)
    r = make_app(FINNHUB_API_KEY="k").test_client().get("/api/news/AAPL").json
    assert [a["sentiment"] for a in r["articles"]] == ["bull"] and r["articles"][0]["time_ago"].endswith("d ago")
    assert "token" not in calls[0][1]
    assert date.fromisoformat(calls[0][1]["from"])
