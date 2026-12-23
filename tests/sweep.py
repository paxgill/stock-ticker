"""Every route once, used by test_all_routes.py and to check a running server:

    python tests/sweep.py http://127.0.0.1:5055 [ok|down]
"""
import json
import sys
import time
from datetime import date, timedelta

ago = lambda n: (date.today() - timedelta(days=n)).isoformat()


def steps(expiration):
    """(method, path, body). Ordered so each one has the data it needs."""
    return [
        ("GET", "/", None), ("GET", "/api/health", None), ("GET", "/api/session", None), ("POST", "/api/login", {}),
        ("GET", "/api/validate/AAPL", None), ("POST", "/api/quote/first", {"tickers": ["AAPL", "ZZZZ"]}), ("POST", "/api/quote", {"tickers": ["AAPL"]}),
        ("POST", "/api/quote", {"tickers": ["AAPL", "NANN", "ZZZZ", "NEWCO"]}),
        ("POST", "/api/watchlist", {"symbol": "AAPL"}), ("POST", "/api/watchlist", {"symbol": "KO"}), ("PUT", "/api/watchlist/AAPL", {"tags": ["x"], "tier": "Core Hold"}),
        ("POST", "/api/watchlist/import", {"text": "MSFT, NVDA KO\nTSLA AMD NANN ZZZZ"}), ("GET", "/api/watchlist", None),
        ("POST", "/api/ticker-details", {"tickers": ["AAPL", "KO", "NEWCO", "ZZZZ"]}),
        ("POST", "/api/compare", {"tickers": ["AAPL"], "range": "3M"}),
        ("POST", "/api/correlation", {"tickers": ["AAPL", "MSFT", "KO"]}),
        *[("GET", f"/api/chart/AAPL?range={r}", None) for r in ("1W", "1M", "1Y", "3Y", "5Y")],
        ("GET", "/api/chart/NANN", None), ("GET", "/api/market-summary", None), ("GET", "/api/heatmap", None),
        ("GET", "/api/news/AAPL", None), ("GET", "/api/surge-crash/AAPL?type=crash&n=3&period=6mo", None),
        ("GET", "/api/fundamentals/AAPL", None), ("GET", "/api/filings/AAPL", None), ("GET", "/api/data-status", None),
        ("GET", "/api/suggestions", None), ("GET", "/api/evidence", None), ("GET", "/api/quote/saved", None), ("GET", "/api/suggestions/export/csv", None),
        ("GET", "/api/presets", None), ("GET", "/api/strategies/presets", None),
        ("POST", "/api/profiles", {"name": "Mine", "is_active": True}), ("GET", "/api/profiles", None),
        ("PUT", "/api/profiles/1", {"name": "Mine 2"}), ("POST", "/api/profiles/1/activate", {}),
        ("POST", "/api/profiles/from-preset/mean_reversion_rsi2", {"is_active": False}), ("DELETE", "/api/profiles/2", None),
        ("POST", "/api/portfolio", {"symbol": "AAPL", "shares": 5, "cost_basis": 100}),
        ("PUT", "/api/portfolio/1", {"shares": 6}), ("POST", "/api/portfolio/import", {"text": "KO,5,60,2025-01-02"}),
        ("GET", "/api/portfolio", None), ("POST", "/api/portfolio/summary", {"quotes": {"AAPL": {"price": 190, "change": 1}}}),
        ("GET", "/api/portfolio/export/csv", None), ("GET", "/api/portfolio/risk", None),
        ("POST", "/api/position-size", {"entry": 100, "stop": 95, "equity": 10000, "risk_pct": 1, "max_position_pct": 20}),
        ("DELETE", "/api/portfolio/1", None),
        ("POST", "/api/trades", {"symbol": "AAPL", "action": "Buy", "shares": 5, "price": 100, "date": ago(30)}),
        ("POST", "/api/portfolio/fifo-preview", {"symbol": "AAPL", "shares": 2, "price": 130}),
        ("GET", f"/api/trades?symbol=AAPL&action=Buy&start={ago(60)}&end={ago(1)}", None), ("GET", "/api/portfolio/lots", None),
        ("PUT", "/api/trades/1", {"notes": "hi"}), ("GET", "/api/trades/export/csv", None), ("DELETE", "/api/trades/1", None),
        ("GET", "/api/options/expirations/AAPL", None), ("GET", f"/api/options/chain/AAPL/{expiration}", None),
        ("GET", "/api/options/summary/AAPL", None), ("GET", "/api/options/signals/strategies", None),
        ("GET", "/api/options/signals/recommend/iron_condor?dte_min=20&dte_max=60&take_profit=40", None),
        ("GET", "/api/options/signals/recommend/pmcc?tickers=AAPL,F", None),
        ("GET", "/api/options/signals/scan?strategy_id=bull_put_spread&top_n=3", None),
        ("POST", "/api/backtest", {"symbol": "AAPL", "preset_key": "trend_following", "cost_bps": 5}),
        ("POST", "/api/backtest/basket", {"top_k": 1, "cost_bps": 5}),
        ("POST", "/api/scoreboard/backfill", {"lookback_days": 180}), ("GET", "/api/scoreboard?horizon=20&benchmark=spy", None),
        ("GET", "/api/scoreboard/AAPL", None), ("GET", f"/api/timemachine/AAPL?as_of={ago(60)}", None),
        ("GET", f"/api/timemachine/AAPL?as_of={ago(900)}", None),
        ("PUT", "/api/preferences", {"interval": 300, "density": "compact"}), ("GET", "/api/preferences", None),
        ("GET", "/api/alerts/events", None), ("POST", "/api/alerts/check", {}), ("POST", "/api/alerts/events/seen", {}),
        ("POST", "/api/alerts/test-webhook", {}),
        ("GET", "/api/ai/status", None), ("GET", "/api/ai/briefing", None), ("GET", "/api/ai/signal-explanation/AAPL", None),
        ("GET", f"/api/ai/timemachine-explain/AAPL?as_of={ago(60)}", None), ("POST", "/api/ai/journal-review", {}),
        ("POST", "/api/ai/watchlist-query", {"query": "x"}), ("POST", "/api/ai/backtest-postmortem", {}),
        ("POST", "/api/ai/scoreboard-postmortem", {}),
        ("GET", "/api/backup", None), ("POST", "/api/restore", {"watchlist": [{"symbol": "F"}]}),
        ("DELETE", "/api/watchlist/AAPL", None), ("POST", "/api/reset", {"confirm": "RESET"}), ("POST", "/api/logout", {}),
    ]


def strict(text):
    """Parses JSON and refuses NaN and Infinity"""
    def refuse(x):
        raise ValueError(f"{x} in the response")
    return json.loads(text, parse_constant=refuse)


if __name__ == "__main__":
    import requests
    base, mode = sys.argv[1].rstrip("/"), sys.argv[2] if len(sys.argv) > 2 else "ok"
    bad = 0
    todo = steps((date.today() + timedelta(days=31)).isoformat())
    for method, path, body in todo:
        t = time.time()
        r = requests.request(method, base + path, json=body, timeout=120)
        ok = r.status_code < 400 or (mode == "down" and r.status_code in (404, 503))
        if "json" in r.headers.get("Content-Type", ""):
            strict(r.text)
        bad += not ok
        note = r.json().get("error", "") if r.status_code >= 400 else ""
        print(f"{'ok  ' if ok else 'FAIL'} {r.status_code} {time.time() - t:5.2f}s {method:6} {path} {note}")
    print(f"{len(todo)} requests, {bad} failed")
    sys.exit(bool(bad))
