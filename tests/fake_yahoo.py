"""Pretend Yahoo for tests and the dev server.

It replaces yfinance's network layer and nothing else, so column shapes,
FastInfo, calendars and option chains all come out of yfinance's own parsing
code. Prices are random but the same on every run.

    fake_yahoo.install()
    fake_yahoo.set_mode("down")          # ok, down or rate_limited

Symbols starting with ZZ don't exist. NEWCO has 40 days of history. SPLT had a
4:1 split 15 days ago. NANN has gaps in its data, like Yahoo sometimes does.
"""
import json
import math
import tempfile
import zlib
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
)
from yfinance.data import YfData
from yfinance.exceptions import YFRateLimitError

NY = ZoneInfo("America/New_York")
BARS = 1800
LAST_PRICE = {
    "AAPL": 190, "MSFT": 415, "NVDA": 130, "TSLA": 250, "SPY": 590, "AMD": 140, "F": 11,
    "GOOGL": 175, "AMZN": 205, "META": 560, "JPM": 240, "KO": 63, "XOM": 112,
    "^GSPC": 5900, "^IXIC": 19000, "^DJI": 43000,
}
# (daily drift, daily volatility), so some tickers clearly trend
STYLE = {
    "NVDA": (0.0016, 0.020), "TSLA": (-0.0012, 0.030), "KO": (0.0001, 0.007),
    "AMD": (0.0000, 0.026), "SPY": (0.0000, 0.001), "F": (-0.0006, 0.018),
}
NAMES = {"AAPL": "Apple Inc.", "MSFT": "Microsoft Corporation", "NVDA": "NVIDIA Corporation",
         "TSLA": "Tesla, Inc.", "AMD": "Advanced Micro Devices, Inc.", "F": "Ford Motor Company",
         "KO": "The Coca-Cola Company", "SPY": "SPDR S&P 500 ETF Trust", "GOOGL": "Alphabet Inc.",
         "AMZN": "Amazon.com, Inc.", "META": "Meta Platforms, Inc.", "JPM": "JPMorgan Chase & Co.",
         "XOM": "Exxon Mobil Corporation"}
SECTORS = {"KO": "Consumer Defensive", "F": "Consumer Cyclical", "TSLA": "Consumer Cyclical",
           "AMZN": "Consumer Cyclical", "JPM": "Financial Services", "XOM": "Energy"}
ETFS = {"SPY", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLRE", "XLB", "XLC"}
RANGE_DAYS = {"mo": 30.5, "y": 365.25, "wk": 7}

state = {"mode": "ok", "requests": []}
_cache = {}


class _NYSE(AbstractHolidayCalendar):
    rules = [Holiday("New Year", month=1, day=1, observance=nearest_workday), USMartinLutherKingJr,
             USPresidentsDay, GoodFriday, USMemorialDay,
             Holiday("Juneteenth", month=6, day=19, observance=nearest_workday),
             Holiday("July 4", month=7, day=4, observance=nearest_workday), USLaborDay,
             USThanksgivingDay, Holiday("Christmas", month=12, day=25, observance=nearest_workday)]


def market_date():
    """Today in New York, or yesterday if the market hasn't opened yet"""
    now = datetime.now(NY)
    return (now - timedelta(hours=9, minutes=30)).date()


def trading_days(n=BARS):
    end = pd.Timestamp(market_date())
    days = pd.bdate_range(end=end, periods=int(n * 1.06))
    return days[~days.isin(_NYSE().holidays(days[0], days[-1]))][-n:]


_late_close: dict = {}


def prices(symbol):
    """Split-adjusted daily bars as Yahoo stores them, before dividend adjustment"""
    key = (symbol, market_date())
    if key in _cache:
        return _cache[key]
    days = trading_days()
    n = len(days)
    rng = np.random.default_rng(zlib.crc32(symbol.encode()))
    market = np.random.default_rng(7).normal(0.0004, 0.009, n)
    drift, vol = STYLE.get(symbol, (0.0001, 0.013))
    close = np.exp(np.cumsum(market + rng.normal(drift, vol, n)))
    close *= LAST_PRICE.get(symbol, 50 + zlib.crc32(symbol.encode()) % 200) / close[-1]
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.005, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.005, n)))
    volume = (2e7 * np.exp(rng.normal(0, 0.35, n))).astype("int64")
    # A small dividend every 63 days makes Adj Close different from Close
    adj = close.copy()
    if symbol in ("AAPL", "KO", "JPM", "XOM", "MSFT"):
        for i in range(n - 30, 0, -63):
            adj[:i] *= 0.997
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                       "adjclose": adj, "volume": volume}, index=days)
    if symbol == "NEWCO":
        df = df.tail(40)
    if symbol == "NANN":
        df = df.astype(float)
        df.iloc[-40] = np.nan                                  # whole bar missing
        df.iloc[-5, df.columns.get_loc("volume")] = np.nan     # one field missing
        df.iloc[-1, df.columns.get_loc("close")] = np.nan      # today's bar half filled in
        df.iloc[-1, df.columns.get_loc("adjclose")] = np.nan
    if symbol == "LATE":                                       # just after the close: only the
        _late_close[key] = float(df["close"].iloc[-1])         # header has today's price
        df = df.astype(float)
        df.iloc[-1, [df.columns.get_loc(c) for c in ("close", "adjclose")]] = np.nan
    _cache[key] = df
    return df


class Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return json.loads(self.text)


def _clean(values):
    return [None if v is None or not math.isfinite(float(v)) else float(v) for v in values]


def _stamp(day, hour=9, minute=30):
    return int(datetime.combine(day, time(hour, minute), NY).timestamp())


def _in_range(df, params):
    rng = params.get("range")
    if rng and rng != "max":
        if rng.endswith("d"):
            return df.tail(int(rng[:-1]))
        unit = "mo" if rng.endswith("mo") else "wk" if rng.endswith("wk") else "y"
        start = df.index[-1] - pd.Timedelta(days=float(rng[:-len(unit)]) * RANGE_DAYS[unit])
        return df[df.index >= start]
    if params.get("period1"):
        lo = pd.Timestamp(int(params["period1"]), unit="s")
        hi = pd.Timestamp(int(params["period2"]), unit="s")
        return df[(df.index >= lo.normalize()) & (df.index < hi)]
    return df


def _chart(symbol, params):
    if symbol.startswith("ZZ"):
        return {"chart": {"result": None, "error": {
            "code": "Not Found", "description": "No data found, symbol may be delisted"}}}
    df = _in_range(prices(symbol), params)
    interval = params.get("interval", "1d")
    if interval in ("1h", "60m"):
        rows, stamps = [], []
        for day, r in df.iterrows():
            path = np.linspace(r["open"], r["close"], 8)
            for h in range(7):
                stamps.append(_stamp(day.date(), 9 + h))
                rows.append({"open": path[h], "close": path[h + 1],
                             "high": max(path[h], path[h + 1]) * 1.001,
                             "low": min(path[h], path[h + 1]) * 0.999, "volume": r["volume"] / 7})
        df = pd.DataFrame(rows)
    else:
        if interval == "1wk":
            df = df.resample("W-MON", label="left", closed="left").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last",
                 "adjclose": "last", "volume": "sum"}).dropna()
        stamps = [_stamp(d.date()) for d in df.index]
    full = prices(symbol)["close"].dropna()
    today = market_date()
    header_price = _late_close.get((symbol, today), float(full.iloc[-1]))
    header_day = today if symbol == "LATE" else full.index[-1].date()
    before = float(full[full.index < pd.Timestamp(header_day)].iloc[-1])
    gap = state.get("gap")
    if gap and symbol in gap["symbols"]:
        if interval in ("1h", "60m"):
            if gap.get("no_hours"):
                raise ConnectionError("no hourly bars")
        elif gap["how"] == "gone":              # as Yahoo did on 23 December 2026
            keep = [i for i, d in enumerate(df.index) if d.date() != gap["day"]]
            df, stamps = df.iloc[keep], [stamps[i] for i in keep]
        else:
            df = df.copy()
            df.loc[pd.Timestamp(gap["day"])] = float("nan")
    period = {"timezone": "EST", "start": _stamp(today), "end": _stamp(today, 16, 0),
              "gmtoffset": -18000}
    meta = {
        "currency": "USD", "symbol": symbol, "exchangeName": "NMS", "fullExchangeName": "NasdaqGS",
        "instrumentType": "ETF" if symbol in ETFS else "EQUITY", "firstTradeDate": 345479400,
        "regularMarketTime": _stamp(header_day, 16, 0), "hasPrePostMarketData": True,
        "gmtoffset": -18000, "timezone": "EST", "exchangeTimezoneName": "America/New_York",
        "regularMarketPrice": header_price, "regularMarketChangePercent": round((header_price / before - 1) * 100, 3),
        "fulldayPrice": state.get("late", {}).get(symbol, header_price), "chartPreviousClose": float(full.iloc[-2]),
        "previousClose": float(full.iloc[-2]), "scale": 3, "priceHint": 2,
        "currentTradingPeriod": {"pre": period, "regular": period, "post": period},
        "tradingPeriods": [[period]], "dataGranularity": interval, "range": params.get("range", ""),
        "validRanges": ["1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"]}
    quote = {k: _clean(df[k]) for k in ("open", "high", "low", "close", "volume")}
    result = {"meta": meta, "timestamp": stamps, "indicators": {"quote": [quote]}}
    if "adjclose" in df:
        result["indicators"]["adjclose"] = [{"adjclose": _clean(df["adjclose"])}]
    if symbol == "SPLT" and "adjclose" in df and len(df) > 16:
        at = stamps[-15]
        result["events"] = {"splits": {str(at): {"date": at, "numerator": 4, "denominator": 1,
                                                 "splitRatio": "4:1"}}}
    return {"chart": {"result": [result], "error": None}}


def expirations():
    today = date.today()
    return [today + timedelta(days=d) for d in (3, 10, 17, 31, 45, 66, 94, 185, 367)]


def _bs(spot, k, t, vol, call):
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    d1 = (math.log(spot / k) + (0.04 + vol * vol / 2) * t) / (vol * math.sqrt(t))
    c = spot * n(d1) - k * math.exp(-0.04 * t) * n(d1 - vol * math.sqrt(t))
    return c if call else c - spot + k * math.exp(-0.04 * t)


def _utc_midnight(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def _options(symbol, params):
    if symbol.startswith("ZZ") or symbol in ("NEWCO", "^GSPC"):
        return {"optionChain": {"result": [], "error": None}}
    exps = expirations()
    want = int(params["date"]) if params.get("date") else _utc_midnight(exps[0])
    exp = datetime.fromtimestamp(want, timezone.utc).date()
    spot = float(prices(symbol)["close"].dropna().iloc[-1])
    t = max((exp - date.today()).days, 1) / 365
    step = 5 if spot >= 200 else 2.5 if spot >= 50 else 0.5
    strikes = sorted({round(spot * (0.65 + 0.025 * i) / step) * step for i in range(29)})
    rng = np.random.default_rng(zlib.crc32(f"{symbol}{exp}".encode()))
    sides = {"calls": [], "puts": []}
    for side, call in (("calls", True), ("puts", False)):
        for k in strikes:
            m = math.log(k / spot)
            vol = 0.30 + 0.6 * m * m - 0.1 * m
            p = max(_bs(spot, k, t, vol, call), 0.01)
            sides[side].append({
                "contractSymbol": f"{symbol}{exp:%y%m%d}{'C' if call else 'P'}{int(k * 1000):08d}",
                "strike": k, "currency": "USD", "lastPrice": round(p, 2), "change": 0.0,
                "percentChange": 0.0, "openInterest": int(rng.integers(0, 9000)),
                "bid": round(p * 0.98, 2), "ask": round(p * 1.02, 2), "contractSize": "REGULAR",
                "expiration": want, "lastTradeDate": _stamp(date.today(), 15, 0),
                "impliedVolatility": round(vol, 4), "inTheMoney": (spot > k) == call})
            if rng.random() > 0.1:            # Yahoo leaves volume out when nothing traded
                sides[side][-1]["volume"] = int(rng.integers(0, 4000))
    return {"optionChain": {"error": None, "result": [{
        "underlyingSymbol": symbol, "expirationDates": [_utc_midnight(e) for e in exps],
        "strikes": strikes, "quote": {"regularMarketPrice": spot},
        "options": [{"expirationDate": want, **sides}]}]}}


def _summary(symbol, params):
    if symbol.startswith("ZZ"):
        return {"quoteSummary": {"result": None, "error": {"code": "Not Found"}}}
    p = prices(symbol).dropna()
    last = float(p["close"].iloc[-1])
    out = {"symbol": symbol}
    if "calendarEvents" in params.get("modules", ""):
        days = 5 + zlib.crc32(symbol.encode()) % 60
        when = int(datetime.combine(date.today() + timedelta(days=days), time(21), timezone.utc).timestamp())
        out["calendarEvents"] = {"maxAge": 1, "earnings": {} if symbol in ETFS else {
            "earningsDate": [when], "isEarningsDateEstimate": False,
            "earningsAverage": 1.5, "earningsLow": 1.2, "earningsHigh": 1.9,
            "revenueAverage": 9e10, "revenueLow": 8e10, "revenueHigh": 1e11}}
        if "summaryDetail" not in params["modules"]:
            return {"quoteSummary": {"result": [out], "error": None}}
    etf = symbol in ETFS
    out.update({
        "assetProfile": {} if etf else {"sector": SECTORS.get(symbol, "Technology"),
                                        "industry": "Widgets", "country": "United States"},
        "summaryDetail": {"beta": 1.2, "marketCap": 3.1e12, "forwardPE": 28.1, "trailingPE": 33.0,
                          "dividendRate": round(last * 0.0044, 4), "dividendYield": 0.0044,
                          "trailingAnnualDividendYield": 0.0043, "previousClose": float(p["close"].iloc[-2]),
                          "fiftyTwoWeekHigh": float(p["high"].tail(252).max()),
                          "fiftyTwoWeekLow": float(p["low"].tail(252).min())},
        "defaultKeyStatistics": {"shortPercentOfFloat": 0.031 if symbol != "TSLA" else 0.18},
        "financialData": {} if etf else {"revenueGrowth": 0.06, "earningsGrowth": 0.11,
                                         "profitMargins": 0.24, "currentPrice": last},
        "quoteType": {"quoteType": "ETF" if etf else "EQUITY", "longName": NAMES.get(symbol, f"{symbol} Inc.")}})
    return {"quoteSummary": {"result": [out], "error": None}}


def _spark(params):
    symbols = params["symbols"].upper().split(",")
    if len(symbols) > 20:
        raise ValueError("Number of symbols needs to be less than or equal to 20")
    rows = []
    for s in symbols:
        if s.startswith("ZZ"):
            continue
        chart = _chart(s, params)["chart"]["result"][0]
        rows.append({"symbol": s, "response": [{"meta": chart["meta"], "timestamp": chart["timestamp"], "indicators": {
            "quote": [{"close": chart["indicators"]["quote"][0]["close"]}]}}]})
    return {"spark": {"result": rows, "error": None}}


def _quote(symbols):
    rows = [_quote_row(s) for s in symbols.split(",") if not s.startswith("ZZ")]
    return {"quoteResponse": {"error": None, "result": rows}}


def _quote_row(symbol):
    p = prices(symbol).dropna()
    last, day = float(p["close"].iloc[-1]), p.index[-1].date()
    if symbol == "LATE":
        last, day = _late_close[(symbol, market_date())], market_date()
    bar = prices(symbol).loc[pd.Timestamp(day)]
    return {
        "exchangeTimezoneName": "America/New_York", "regularMarketTime": _stamp(day, 16, 0),
        "regularMarketOpen": float(bar["open"]), "regularMarketDayHigh": float(bar["high"]),
        "regularMarketDayLow": float(bar["low"]), "regularMarketVolume": float(bar["volume"]),
        "symbol": symbol, "longName": NAMES.get(symbol, f"{symbol} Inc."), "regularMarketPrice": last,
        "regularMarketPreviousClose": float(p["close"][p.index < pd.Timestamp(day)].iloc[-1]), "marketState": "POST",
        "postMarketPrice": round(last * 1.004, 2), "postMarketChangePercent": 0.4,
        "preMarketPrice": round(last * 0.997, 2), "preMarketChangePercent": -0.3,
        "fiftyTwoWeekHigh": float(p["high"].tail(252).max()),
        "fiftyTwoWeekLow": float(p["low"].tail(252).min()),
        "dividendYield": 0.44, "dividendRate": round(last * 0.0044, 4)}   # a percent, unlike summaryDetail


def _timeseries(symbol, params):
    """Six quarters of statements. Everything else comes back empty."""
    result = []
    today = date.today()
    ends = sorted(date(y, m, d) for y in range(today.year - 2, today.year + 1)
                  for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)) if date(y, m, d) < today)[-6:]
    base = {"quarterlyTotalRevenue": 9.0e10, "quarterlyNetIncome": 2.1e10,
            "quarterlyFreeCashFlow": 2.4e10, "quarterlyOperatingCashFlow": 2.7e10,
            "quarterlyCapitalExpenditure": -3.0e9, "quarterlyGrossProfit": 4.0e10,
            "quarterlyOperatingIncome": 2.6e10}
    for name in params.get("type", "").split(","):
        row = {"meta": {"symbol": [symbol], "type": [name]}}
        if name in base and symbol not in ETFS and not symbol.startswith("ZZ"):
            row["timestamp"] = [_utc_midnight(e) for e in ends]
            row[name] = [{"asOfDate": e.isoformat(), "periodType": "3M", "currencyCode": "USD",
                          "reportedValue": {"raw": base[name] * (1 + 0.02 * i), "fmt": ""}}
                         for i, e in enumerate(ends)]
        result.append(row)
    return {"timeseries": {"result": result, "error": None}}


def _answer(url, params=None):
    parsed = urlparse(url)
    params = {**{k: v[0] for k, v in parse_qs(parsed.query).items()}, **(params or {})}
    params = {k: str(v) for k, v in params.items()}
    state["requests"].append(parsed.path)
    if state["mode"] == "down":
        raise ConnectionError("fake Yahoo is unreachable")
    if state["mode"] == "rate_limited":
        raise YFRateLimitError()
    path = parsed.path
    symbol = path.rstrip("/").split("/")[-1].upper()
    if "/finance/chart/" in path:
        return _chart(symbol, params)
    if "/finance/options/" in path:
        return _options(symbol, params)
    if "quoteSummary" in path:
        return _summary(symbol, params)
    if path.endswith("/finance/quote"):
        return _quote(params["symbols"].upper())
    if path.endswith("/finance/spark"):
        return _spark(params)
    if "timeseries" in path:
        return _timeseries(symbol, params)
    raise AssertionError(f"fake Yahoo has no answer for {url}")


def set_mode(mode):
    assert mode in ("ok", "down", "rate_limited")
    state["mode"] = mode


def install():
    """Swap out the network. Safe to call more than once."""
    yf.set_tz_cache_location(tempfile.mkdtemp(prefix="yf-cache-"))
    YfData.get = lambda self, url, params=None, timeout=30: Response(_answer(url, params))
    YfData.cache_get = lambda self, url, params=None, timeout=30: Response(_answer(url, params))
    YfData.get_raw_json = lambda self, url, params=None, timeout=30: _answer(url, params)

    def no_post(self, *a, **k):
        raise ConnectionError("fake Yahoo does not take POST requests")
    YfData.post = no_post
