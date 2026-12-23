import numpy as np
import pytest
from helpers import bars

from pgstock.portfolio import blended_cost, build_book, build_open_lots, fifo_preview, fifo_realized
from pgstock.risk import portfolio_risk, position_size


def t(action, shares, price, day="2024-01-01", id=None):
    return {"action": action, "shares": shares, "price": price, "date": day, "id": id}


BUYS = [t("Buy", 10, 100, "2024-01-01", 1), t("Buy", 10, 120, "2024-02-01", 2)]


# FIFO
def test_fifo_longs():
    lots = build_open_lots(BUYS)
    assert blended_cost(lots) == (20, 110.0)
    assert fifo_realized(lots, 15, 130) == 350.0           # 10 at +30 and 5 at +10
    left = build_open_lots(BUYS + [t("Sell", 12, 130, "2024-03-01", 3)])
    assert blended_cost(left) == (8, 120)


def test_fifo_preview():
    p = fifo_preview(BUYS, 5, 130)
    assert p["realized_pnl"] == 150.0 and p["sufficient_lots"] is True
    assert fifo_preview(BUYS, 25, 130)["sufficient_lots"] is False
    assert fifo_realized(build_open_lots([]), 5, 100) == 0.0


def test_short_then_cover_makes_money_and_leaves_nothing():
    short = [t("Short", 10, 100)]
    p = fifo_preview(short, 10, 80, "Cover")
    assert p["realized_pnl"] == 200 and p["side"] == "short" and p["sufficient_lots"]
    book = build_book(short + [t("Cover", 10, 80, "2024-01-02")])
    assert not book["long"] and not book["short"]


def test_longs_and_shorts_stay_apart():
    book = build_book([t("Buy", 5, 100), t("Short", 3, 110), t("Sell", 9, 120)])
    assert not book["long"] and blended_cost(book["short"]) == (3, 110)


def test_a_sell_cannot_use_shares_bought_later():
    later = [t("Buy", 10, 100, "2026-06-01")]
    p = fifo_preview(later, 10, 120, "Sell", "2026-01-01")
    assert p["realized_pnl"] == 0 and p["sufficient_lots"] is False


# Journal routes
def add(client, **d):
    return client.post("/api/trades", json=d)


def test_journal_fills_in_pnl(client):
    for shares, price, day in ((10, 100, "2024-01-01"), (10, 120, "2024-02-01")):
        assert add(client, symbol="AAPL", action="Buy", shares=shares, price=price, date=day).status_code == 201
    r = add(client, symbol="AAPL", action="Sell", shares=15, price=130, date="2024-03-01")
    assert r.json["realized_pnl"] == 350.0
    r = client.post("/api/portfolio/fifo-preview", json={"symbol": "AAPL", "shares": 5, "price": 130})
    assert r.json["realized_pnl"] == 50
    lot = client.get("/api/portfolio/lots").json[0]
    assert (lot["symbol"], lot["open_shares"], lot["side"]) == ("AAPL", 5, "long")


def test_journal_short_and_cover(client):
    add(client, symbol="TSLA", action="Short", shares=10, price=100, date="2024-01-01")
    assert client.get("/api/portfolio/lots").json[0]["side"] == "short"
    assert add(client, symbol="TSLA", action="Cover", shares=10, price=80, date="2024-01-05").json["realized_pnl"] == 200
    assert client.get("/api/portfolio/lots").json == []


def test_journal_pnl_edge_cases(client):
    # A leftover P&L from switching Sell to Buy in the form is ignored, and a typed 0 stays 0
    assert add(client, symbol="A", action="Buy", shares=1, price=10, date="2024-01-01", realized_pnl=55).json["realized_pnl"] is None
    assert add(client, symbol="A", action="Sell", shares=1, price=20, date="2024-01-02", realized_pnl=0).json["realized_pnl"] == 0


def test_journal_filters_and_edit(client):
    add(client, symbol="AAPL", action="buy", shares=1, price=10, date="2024-01-01")
    add(client, symbol="MSFT", action="Buy", shares=1, price=10, date="2024-05-01", signal_triggered=True, signal_type="BUY")
    assert [x["symbol"] for x in client.get("/api/trades?symbol=msft").json] == ["MSFT"]
    assert len(client.get("/api/trades?action=Buy&start=2024-02-01&end=2024-06-01").json) == 1
    tid = client.get("/api/trades?symbol=AAPL").json[0]["id"]
    assert client.put(f"/api/trades/{tid}", json={"notes": "x", "realized_pnl": 0}).json["realized_pnl"] == 0
    assert "MSFT" in client.get("/api/trades/export/csv").text
    assert client.delete(f"/api/trades/{tid}").json == {"ok": True}
    assert client.delete(f"/api/trades/{tid}").status_code == 404


# Positions
def test_portfolio_csv_round_trip(client):
    text = 'symbol,shares,cost_basis,date\nTSLA,5,200,2024-05-01\nBAD\nKO,x,1\nF,-3,10\n"KO",2,60,,"held, long"'
    r = client.post("/api/portfolio/import", json={"text": text}).json
    assert r["added"] == 2
    assert [x["status"] for x in r["results"]].count("bad format") == 1
    out = client.get("/api/portfolio/export/csv")
    assert out.mimetype == "text/csv" and "TSLA" in out.text
    assert client.post("/api/portfolio/import", json={"text": out.text}).json["added"] == 2


def test_csv_export_disarms_formulas(client):
    client.post("/api/portfolio", json={"symbol": "KO", "shares": 1, "cost_basis": 1, "notes": "=HYPERLINK(1)"})
    assert "'=HYPERLINK" in client.get("/api/portfolio/export/csv").text


def test_summary(client):
    for s, n, c in (("AAPL", 10, 100), ("KO", 10, 50)):
        client.post("/api/portfolio", json={"symbol": s, "shares": n, "cost_basis": c})
    r = client.post("/api/portfolio/summary", json={"quotes": {"AAPL": {"price": 120, "change": 2}, "KO": {"error": "No data"}}}).json
    assert (r["total_value"], r["total_pnl"], r["day_gain"]) == (1700, 200, 20)
    assert r["best_performer"]["symbol"] == "AAPL" and r["worst_performer"]["symbol"] == "KO" and r["unpriced"] == ["KO"]


# Risk
def returns_to_bars(r):
    return bars(100 * np.cumprod(1 + np.r_[0, r]))


def test_risk_against_matrix_maths():
    rng = np.random.default_rng(0)
    m = rng.normal(0, 0.01, 252)
    a, b = 1.5 * m + rng.normal(0, 0.005, 252), 0.5 * m + rng.normal(0, 0.005, 252)
    out = portfolio_risk({"A": 7500.0, "B": 2500.0}, {"A": returns_to_bars(a), "B": returns_to_bars(b)}, returns_to_bars(m), {"A": "Tech"})
    w, cov = np.array([0.75, 0.25]), np.cov(np.c_[a, b], rowvar=False)
    assert out["volatility"] == pytest.approx(np.sqrt(w @ cov @ w * 252) * 100, abs=0.01)
    assert out["beta"] == pytest.approx(0.75 * 1.5 + 0.25 * 0.5, abs=0.1)
    assert sum(p["risk_share"] for p in out["positions"]) == pytest.approx(100, abs=0.2)
    assert out["positions"][0]["risk_share"] > out["positions"][0]["weight"]
    assert out["hhi"] == 0.625 and out["effective_holdings"] == 1.6
    assert out["var_95_1d"] == pytest.approx(-np.percentile(np.c_[a, b] @ w, 5) * 10000, abs=1)
    assert out["sector_weights"] == [{"sector": "Tech", "weight": 75.0}, {"sector": "Unknown", "weight": 25.0}]
    assert not out["insufficient"]


def test_risk_without_enough_data():
    out = portfolio_risk({"A": 100.0, "B": 50.0}, {"A": bars([100] * 30)}, None, {})
    assert out["insufficient"] and out["missing"] == ["B"] and out["volatility"] is None and out["top_weight"] == 100
    assert portfolio_risk({}, {}, None, {})["insufficient"]


def test_risk_route(client):
    assert client.get("/api/portfolio/risk").json["insufficient"] is True
    for s in ("AAPL", "KO", "AAPL"):
        client.post("/api/portfolio", json={"symbol": s, "shares": 5, "cost_basis": 100})
    r = client.get("/api/portfolio/risk").json
    assert len(r["positions"]) == 2 and r["observations"] == 252 and r["beta"] is not None
    assert {"Technology", "Consumer Defensive"} == {s["sector"] for s in r["sector_weights"]}


def test_position_size():
    r = position_size(100, 95, 10000, 1, 100)
    assert (r["shares"], r["risk_amount"], r["capped_by"]) == (20, 100, "risk")
    r = position_size(100, 95, 10000, 1, 10)
    assert (r["shares"], r["position_value"], r["capped_by"]) == (10, 1000, "max_position")
    assert position_size(100, 99.9, 10000, 1, 100)["shares"] == 100       # no room for more
    assert position_size(100, 110, 10000, 1)["side"] == "short"
    assert position_size(5000, 4000, 1000, 1)["shares"] == 0


def test_position_size_route(client):
    ok = {"symbol": "aapl", "entry": 100, "stop": 95, "equity": 10000, "risk_pct": 1, "max_position_pct": 50}
    assert client.post("/api/position-size", json=ok).json["shares"] == 20
    for bad in ({"stop": 100}, {"entry": 0}, {"equity": -1}, {"risk_pct": "x"}, {"risk_pct": 200}):
        assert client.post("/api/position-size", json={**ok, **bad}).status_code == 400
