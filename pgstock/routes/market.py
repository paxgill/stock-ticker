"""Quotes, charts and everything else about tickers in general"""
from datetime import date, datetime, timezone

import pandas as pd
from flask import Blueprint, jsonify, request

from .. import charts, fundamentals, market, news, validate
from ..indicators import round_price
from ..models import PortfolioPosition, WatchlistItem, db
from ..narratives import fetch_index_data, generate_market_summary
from ..quotes import get_quotes, prices_first, saved_quotes, year_range
from ..risk import ASYNC_NOTE, correlations
from ..signals import detect_surge_crash
from ..validate import ApiError

bp = Blueprint("market", __name__)

SECTOR_ETFS = {
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Health Care", "XLI": "Industrials",
    "XLY": "Consumer Discret.", "XLP": "Consumer Staples", "XLU": "Utilities", "XLRE": "Real Estate",
    "XLB": "Materials", "XLC": "Communication",
}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def no_data(symbol=None, options=False):
    """The right error for a missing answer: Yahoo is having trouble, or the ticker has no data"""
    state = market.provider.snapshot()
    if options and state["provider"] == "ok" and market.provider.session_refused():
        return ApiError("Yahoo Finance isn't giving out options right now. Try again in a few minutes.", "rate_limited")
    if state["provider"] != "ok":
        return ApiError(market.provider.trouble(), "rate_limited" if state["provider"] == "rate_limited" else "provider_down")
    return ApiError(f"No data for {symbol}." if symbol else "No data right now.", "not_found")


@bp.get("/api/validate/<ticker>")
def validate_ticker(ticker):
    try:
        sym = validate.symbol(ticker)
    except ApiError as e:
        return jsonify({"valid": False, "error": e.message})
    q = get_quotes([sym])[sym]
    if q.get("price") is None:
        failed = q["code"] != "not_found"
        return jsonify({"valid": False, **({"error": q["error"], "code": q["code"]} if failed else {})})
    return jsonify({"valid": True, "name": sym, "price": q["price"]})


@bp.post("/api/quote")
def quotes():
    """Saved quotes if they're fresh, then Yahoo, then old ones marked stale. One bad ticker
    gets its own error and doesn't stop the rest.
    """
    asked = validate.body().get("tickers")
    good, bad = [], {}
    for v in asked if isinstance(asked, list) else []:
        try:
            if v:
                good.append(validate.symbol(v))
        except ApiError as e:
            key = validate.text(str(v)[:40], "Ticker")
            bad[key] = {"error": e.message, "code": e.code, "symbol": key, "stale": False}
    syms = validate.symbols(good if isinstance(asked, list) else asked)
    return jsonify({**bad, **(get_quotes(syms) if syms else {})})


@bp.post("/api/quote/first")
def first():
    """Just the prices, while /api/quote is still collecting the histories. Leaves out tickers it can't
    be faster for.
    """
    return jsonify(prices_first(validate.symbols(validate.body().get("tickers"))))


@bp.get("/api/quote/saved")
def saved():
    """Quotes for the watchlist and portfolio from the database, so the page can show something
    right away. It never waits for Yahoo.
    """
    symbols = {s for m in (WatchlistItem, PortfolioPosition) for (s,) in db.session.query(m.symbol).distinct()}
    return jsonify(saved_quotes(sorted(symbols)))


@bp.post("/api/ticker-details")
def ticker_details():
    """Extended hours prices, 52-week range, short interest and the next earnings date"""
    syms = validate.symbols(validate.body().get("tickers"))
    bars = market.daily_many(syms, "2y", max_age=3600)
    # Asking for a ticker that doesn't exist makes yfinance throw away its Yahoo session
    real = [s for s in syms if s in bars]
    live, extras = market.live_many(real, max_age=900), market.extras_many(real)
    # Quotes need a session, and Yahoo often refuses those for a while. Then the last quote gets too old and
    # the pre-market price used to disappear. This one comes without a session.
    late = market.prices_now(real) if any(s not in live or live[s].age > 120 for s in real) and market.out_of_hours() else {}
    num = lambda x: float(x) if isinstance(x, (int, float)) and x == x and x > 0 else None
    out = {}
    for s in syms:
        i, year = live[s].value if s in live else {}, year_range(bars[s].value) if s in bars else None
        close = num(i.get("regularMarketPrice"))
        state = str(i.get("marketState") or "")
        # Yahoo keeps the old pre-market price around all day, so only show the one that's current
        pre = num(i.get("preMarketPrice")) if state.startswith("PRE") else None
        post = num(i.get("postMarketPrice")) if state.startswith("POST") or state in ("CLOSED", "PREPRE") else None
        if s in late and num(late[s].value.get("price")):
            close, pre, post = late[s].value["price"], late[s].value.get("pre"), late[s].value.get("post")
        pct = lambda p: round((p / close - 1) * 100, 2) if p and close else None
        high = num(i.get("fiftyTwoWeekHigh")) or (year[1] if year else None)
        low = num(i.get("fiftyTwoWeekLow")) or (year[0] if year else None)
        more = extras.get(s) or {}
        short, earn = num(more.get("short")), more.get("date")
        out[s] = {
            "name": i.get("longName") or i.get("shortName"),
            "pre_price": round_price(pre) if pre else None, "pre_pct": pct(pre),
            "post_price": round_price(post) if post else None, "post_pct": pct(post),
            "high_52w": round_price(high) if high else None, "low_52w": round_price(low) if low else None,
            "short_interest": round(short, 4) if short else None,           # 0.15 means 15%
            "earn_date": earn, "days_to_earn": (date.fromisoformat(earn) - market.today_et()).days if earn else None,
        } if i or s in late or year is not None else {}
    return jsonify(out)


@bp.post("/api/compare")
def compare():
    """Percent change since the start for up to 4 tickers"""
    d = validate.body()
    syms = validate.symbols(d.get("tickers"))[:4]
    span = {"1M": "1mo", "3M": "3mo", "6M": "6mo", "1Y": "1y"}.get(str(d.get("range")), "1y")
    if not syms:
        return jsonify({"dates": [], "series": {}})
    got = market.daily_many(syms, span)
    if not got:
        raise no_data()
    table = pd.DataFrame({s: got[s].value["Close"] / got[s].value["Close"].iloc[0] * 100 - 100 for s in syms if s in got})
    return jsonify({"dates": [d.date().isoformat() for d in table.index],
                    "series": {s: [round(float(v), 2) if v == v else None for v in table[s]] for s in table},
                    "missing": [s for s in syms if s not in got]})


@bp.post("/api/correlation")
def correlation():
    """Correlation of daily returns over the last 3 months. Prices themselves would look
    related just because both went up.
    """
    syms = validate.symbols(validate.body().get("tickers"))
    if len(syms) < 2:
        return jsonify({"error": "Need at least 2 tickers", "code": "bad_input", "tickers": [], "matrix": []})
    bars = market.daily_many(syms, "3mo", max_age=1800)
    got = {s: r.value["Close"] for s, r in bars.items() if len(r.value) >= 20}
    short = [s for s in syms if s not in got]
    # Only days they all traded. Otherwise crypto's weekends would throw out every Monday.
    hours = {s: market.closing_hour(bars[s].value) for s in got}
    returns = pd.DataFrame({s: got[s] for s in syms if s in got}).dropna().pct_change().dropna()
    if len(got) < 2 or len(returns) < 15:
        state = market.provider.snapshot()
        why = market.provider.trouble() if state["provider"] != "ok" else "Not enough shared history"
        return jsonify({"error": why, "code": "not_found", "tickers": [], "matrix": [], "missing": short})
    corr, shifted = correlations(returns, hours)
    return jsonify({"note": ASYNC_NOTE if shifted else None, "tickers": list(corr.columns), "matrix": [[round(float(v), 2) if v == v else None for v in row] for row in corr.values],
                    "basis": "daily returns", "observations": len(returns), "missing": short, "generated_at": stamp()})


@bp.get("/api/chart/<ticker>")
def chart(ticker):
    sym = validate.symbol(ticker)
    rng = request.args.get("range", "1Y").upper()
    data = charts.build_chart(sym, rng if rng in charts.RANGES else "1Y")
    if data is None:
        raise no_data(sym)
    fund = fundamentals.chart_fundamentals(sym)
    return jsonify({**data, "fundamentals": fund, "strong_buy": charts.is_strong_buy(fund, data["convergence"])})


@bp.get("/api/market-summary")
def market_summary():
    indices = fetch_index_data()
    state = market.provider.snapshot()
    summary = generate_market_summary(indices)
    if not indices and state["provider"] != "ok":
        summary = no_data().message
    return jsonify({"summary": summary, "indices": indices, "generated_at": stamp()})


@bp.get("/api/heatmap")
def heatmap():
    sectors = []
    for sym, r in market.daily_many(list(SECTOR_ETFS), "1mo").items():
        closes = r.value["CloseRaw"]
        if len(closes) >= 2:
            sectors.append({"symbol": sym, "name": SECTOR_ETFS[sym], "price": round(float(closes.iloc[-1]), 2),
                            "pct": round(market.day_change(r.value)[1], 2), "stale": r.stale})
    if not sectors:
        raise no_data()
    order = list(SECTOR_ETFS)
    sectors.sort(key=lambda s: order.index(s["symbol"]))
    return jsonify({"sectors": sectors, "n_up": sum(s["pct"] > 0 for s in sectors),
                    "n_dn": sum(s["pct"] < 0 for s in sectors), "generated_at": stamp()})


@bp.get("/api/news/<ticker>")
def ticker_news(ticker):
    return jsonify(news.ticker_news(validate.symbol(ticker)))


@bp.get("/api/fundamentals/<ticker>")
def ticker_fundamentals(ticker):
    return jsonify(fundamentals.fundamentals(validate.symbol(ticker)))


@bp.get("/api/filings/<ticker>")
def ticker_filings(ticker):
    return jsonify(fundamentals.filings(validate.symbol(ticker)))


@bp.get("/api/surge-crash/<ticker>")
def surge_crash(ticker):
    """Biggest one-day moves in percent, close to close.

    type is 'surge' or 'crash', n is 1-50, period is a yfinance period like '1y'.
    """
    sym = validate.symbol(ticker)
    kind = validate.choice(request.args.get("type"), ("surge", "crash"), "type", "surge")
    try:
        n = max(1, min(50, int(request.args.get("n", 10))))
    except ValueError:
        n = 10
    period = request.args.get("period", "1y")
    days = {"3y": 1096}.get(period) or market.SPAN_DAYS.get(period)
    if not days:
        period, days = "1y", 366
    span = "5y" if period == "3y" else period
    bars = market.daily(sym, span)
    if bars is None:
        raise no_data(sym)
    bars = bars[bars.index >= bars.index[-1] - pd.Timedelta(days=days)]
    # A day that's missing would turn two moves into one
    dates, changes = detect_surge_crash(bars, detect_type=kind, num_output=n)
    return jsonify({"ticker": sym, "type": kind, "period": period,
                    "results": [{"date": d, "change": c} for d, c in zip(dates, changes)]})
