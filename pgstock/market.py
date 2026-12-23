"""Every Yahoo request goes through here.

Fetches run in parallel, are cached in memory with their age, and are shared by
requests that want the same thing at the same time. If Yahoo rate limits us or
can't be reached we stop asking for a while and serve the last good data marked
as stale.

yf.download isn't used. It makes one request per ticker anyway, and it hides
rate limiting by returning an empty table.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from yfinance.data import YfData
from yfinance.exceptions import YFRateLimitError, YFTickerMissingError

log = logging.getLogger(__name__)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
yf.config.debug.hide_exceptions = False      # we want to know why something failed

NY = ZoneInfo("America/New_York")
SPAN_DAYS = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653, "max": 99999}
WAIT = 25                 # seconds a request waits for Yahoo before giving up on it
KEEP = 24 * 3600          # how long old data stays usable as a stale fallback
MISSING_TTL = 600         # how long to remember that a ticker doesn't exist
MAX_ENTRIES = 600


def now_et() -> datetime:
    return datetime.now(NY)


def today_et():
    return now_et().date()


@dataclass
class Result:
    value: object
    fetched_at: datetime          # aware, UTC
    stale: bool = False

    @property
    def age(self) -> float:
        return (datetime.now(timezone.utc) - self.fetched_at).total_seconds()


class Unavailable(Exception):
    """Yahoo is rate limiting us or can't be reached"""


class Missing(Exception):
    """Yahoo answered, and it has nothing for this ticker"""


class Refused(Exception):
    """Yahoo didn't accept our session, which company info and options need"""


# What Yahoo looks like right now. One per process.
class Provider:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.status, self.message, self.last_success = "ok", None, None
        self.blocked_until, self.strikes = 0.0, 0
        self.session_until, self.session_strikes = 0.0, 0

    def check(self, needs_session=False):
        if time.monotonic() < self.blocked_until or (needs_session and self.session_refused()):
            raise Unavailable(self.message)

    def session_refused(self) -> bool:
        return time.monotonic() < self.session_until

    def session_failed(self):
        """Pauses company info and options only. Prices don't need a session."""
        with self.lock:
            if not self.session_refused():
                self.session_strikes += 1
                self.session_until = time.monotonic() + min(600, 30 * 2 ** (self.session_strikes - 1))

    def succeeded(self):
        with self.lock:
            self.last_success = datetime.now(timezone.utc)
            if time.monotonic() >= self.blocked_until:
                self.status, self.message, self.strikes = "ok", None, 0

    def failed(self, status):
        with self.lock:
            if time.monotonic() < self.blocked_until and self.status == status:
                return                     # the rest of a batch failing for the same reason
            self.strikes += 1
            if status == "rate_limited":
                wait = min(900, 60 * 2 ** (self.strikes - 1))
                self.message = "Yahoo Finance is limiting how often we can ask."
            else:
                wait = min(120, 15 * 2 ** (self.strikes - 1))
                self.message = "Yahoo Finance isn't answering right now."
            self.status, self.blocked_until = status, time.monotonic() + wait
            log.warning("Yahoo %s, waiting %d s before asking again", status, wait)

    def trouble(self) -> str:
        """What's wrong, for when there is nothing saved to show"""
        return f"{self.message or 'Yahoo Finance is having trouble.'} Try again in a few minutes."

    def snapshot(self) -> dict:
        with self.lock:
            message = self.message and f"{self.message} Showing the last prices we got."
            if message is None and self.session_refused():
                message = "Yahoo Finance isn't giving out options and company info right now. Prices still work."
            return {"provider": self.status, "message": message,
                    "last_success": self.last_success.isoformat() if self.last_success else None}


provider = Provider()
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="yahoo")
_lock = threading.Lock()
_cache: dict = {}         # key -> Result, or Missing with a time
_running: dict = {}       # key -> Future


def reset():
    """Forget everything. For tests."""
    with _lock:
        _cache.clear()
        _running.clear()
    provider.reset()


NO_SESSION = ("daily", "hourly")         # kinds of requests that work without one


def _status(error):
    return getattr(getattr(error, "response", None), "status_code", None)


def _is_refusal(error) -> bool:
    return isinstance(error, Refused) or _status(error) in (401, 403)


def _fix_session():
    """When Yahoo limits session tokens, yfinance 1.9 keeps the words "Too Many Requests" as
    the token and uses them from then on. Dropping it makes it ask for a real one.
    """
    data = YfData()
    token = getattr(data, "_crumb", None)
    if isinstance(token, str) and (len(token) > 40 or not token or any(c in token for c in " \r\n<{")):
        data._crumb = None


def _call(fn, needs_session):
    """Runs one Yahoo request and works out what kind of failure it was, if any"""
    provider.check(needs_session)
    try:
        try:
            value = fn()
        except Exception as e:
            if not _is_refusal(e):
                raise
            _fix_session()
            time.sleep(1)
            value = fn()
    except YFRateLimitError:
        provider.failed("rate_limited")
        raise Unavailable from None
    except (YFTickerMissingError, Missing) as e:
        provider.succeeded()               # it did answer
        raise Missing(str(e)) from None
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        log.warning("Could not read Yahoo's answer: %r", e)
        raise Missing(str(e)) from None
    except Exception as e:
        # Connection errors, timeouts, 5xx and HTML instead of JSON
        code = _status(e)
        if _is_refusal(e):
            log.warning("Yahoo didn't accept our session")
            provider.session_failed()
            raise Unavailable from None
        if code in (400, 404) or (isinstance(e, ValueError) and "JSON" not in type(e).__name__):
            raise Missing(str(e)) from None
        log.warning("Yahoo request failed: %r", e)
        provider.failed("rate_limited" if code == 429 else "down")
        raise Unavailable from None
    if needs_session:
        provider.session_strikes = 0
    provider.succeeded()
    return value


def _work(key, fn):
    try:
        try:
            result = Result(_call(fn, key[0] not in NO_SESSION), datetime.now(timezone.utc))
            with _lock:
                if len(_cache) >= MAX_ENTRIES:
                    for k in sorted(_cache, key=lambda k: _cache[k].fetched_at)[:MAX_ENTRIES // 4]:
                        del _cache[k]
                _cache[key] = result
            return result
        except Missing:
            with _lock:
                if key not in _cache:
                    _cache[key] = Result(None, datetime.now(timezone.utc))
            return None
    finally:
        with _lock:
            _running.pop(key, None)


def _start(key, fn, max_age):
    """A finished Result, a Future, or None if we already know there's nothing"""
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            if hit.value is None and hit.age < MISSING_TTL:
                return None
            if hit.value is not None and hit.age < max_age:
                return hit
        if key not in _running:
            _running[key] = _pool.submit(_work, key, fn)
        return _running[key]


def _finish(key, started, deadline):
    if started is None or isinstance(started, Result):
        return started
    try:
        got = started.result(timeout=max(0.05, deadline - time.monotonic()))
        if got is not None:
            return got
    except Exception:
        pass                               # Unavailable, or it took too long
    with _lock:
        old = _cache.get(key)
    if old is not None and old.value is not None and old.age < KEEP:
        return Result(old.value, old.fetched_at, stale=True)
    return None


def fetch_many(jobs: dict, max_age: float, wait: float = WAIT) -> dict:
    """jobs is {key: function}. Returns {key: Result} for the ones that worked."""
    started = {k: _start(k, fn, max_age) for k, fn in jobs.items()}
    deadline = time.monotonic() + wait
    done = {k: _finish(k, s, deadline) for k, s in started.items()}
    return {k: r for k, r in done.items() if r is not None}


# Prices
def flatten_columns(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Plain Open/High/Low/Close columns from any shape yfinance gives.

    yf.download returns (ticker, field) or (field, ticker) pairs, even for one ticker.
    """
    if not isinstance(df.columns, pd.MultiIndex):
        return df
    for level in range(df.columns.nlevels):
        if symbol in df.columns.get_level_values(level):
            return df.xs(symbol, axis=1, level=level)
    raise Missing(f"no columns for {symbol}")


def clean_bars(df: pd.DataFrame, symbol: str = "", intraday: bool = False) -> pd.DataFrame:
    """Adjusted Open/High/Low/Close, Volume, and CloseRaw (the price it really traded at).

    Bars without a close are dropped. fill_last_close has already filled in today's if it could.
    """
    df = flatten_columns(df, symbol)
    if df.empty or "Close" not in df.columns:
        raise Missing("no prices")
    close = pd.to_numeric(df["Close"], errors="coerce")
    adj = pd.to_numeric(df["Adj Close"], errors="coerce").fillna(close) if "Adj Close" in df.columns else close
    factor = (adj / close).where(close > 0)
    out = pd.DataFrame({"Close": adj, "CloseRaw": close}, index=df.index)
    for col in ("Open", "High", "Low"):
        raw = pd.to_numeric(df[col], errors="coerce") if col in df.columns else close
        out[col] = (raw * factor).fillna(adj)
    out["Volume"] = pd.to_numeric(df["Volume"], errors="coerce").fillna(0) if "Volume" in df.columns else 0.0
    index = pd.DatetimeIndex(out.index)
    if index.tz is not None:
        index = index.tz_convert(NY).tz_localize(None) if intraday else index.tz_localize(None)
    out.index = index if intraday else index.normalize()
    out = out[(out["Close"] > 0) & out["Close"].notna()]
    out = out[~out.index.duplicated(keep="last")].sort_index()
    if out.empty:
        raise Missing("no prices")
    return out[["Open", "High", "Low", "Close", "Volume", "CloseRaw"]].astype(float)


def fill_last_close(df, meta):
    """For a while after the close, Yahoo sends today's bar with a blank close, but the same
    answer has the closing price in its header. Without this, yesterday's price looks like today's.
    """
    if df.empty or not hasattr(meta, "get") or not pd.isna(df["Close"].iloc[-1]):
        return df
    price, when = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    try:
        when = when if isinstance(when, pd.Timestamp) else pd.Timestamp(when, unit="s", tz="UTC")
        day = when.tz_convert(df.index.tz).date() if df.index.tz is not None else when.date()
        price = float(price)
    except (TypeError, ValueError):
        return df
    if day != df.index[-1].date() or not 0 < price < float("inf"):
        return df
    df = df.copy()
    for col in ("Close", "Adj Close"):
        if col in df.columns:
            df.loc[df.index[-1], col] = price
    return df


def _daily_bars(symbol, span):
    ticker = yf.Ticker(symbol)
    df = ticker.history(period=span, interval="1d", auto_adjust=False, actions=False)
    if not df.empty and "Close" in df.columns and pd.isna(df["Close"].iloc[-1]):
        df = fill_last_close(df, ticker.history_metadata)
    return clean_bars(df, symbol)


def _slice(df, span):
    return df[df.index >= df.index[-1] - pd.Timedelta(days=SPAN_DAYS[span])]


def daily_many(symbols, span="2y", max_age=300, wait=WAIT) -> dict:
    """{symbol: Result with a table of daily bars}. Tickers that failed are left out."""
    out, jobs = {}, {}
    for s in dict.fromkeys(symbols):
        for longer in ("5y", "10y", "max"):        # a longer history already has this one in it
            if SPAN_DAYS[longer] > SPAN_DAYS[span]:
                with _lock:
                    hit = _cache.get(("daily", s, longer))
                if hit is not None and hit.value is not None and hit.age < max_age:
                    out[s] = Result(_slice(hit.value, span), hit.fetched_at)
                    break
        else:
            jobs[("daily", s, span)] = lambda s=s: _daily_bars(s, span)
    out.update({k[1]: r for k, r in fetch_many(jobs, max_age, wait).items()})
    return out


def daily(symbol, span="2y", max_age=300):
    """Daily bars for one ticker, or None"""
    r = daily_many([symbol], span, max_age).get(symbol)
    return r.value if r else None


def hourly(symbol, max_age=300):
    """Hourly bars for the last 5 trading days, or None"""
    key = ("hourly", symbol)
    r = fetch_many({key: lambda: clean_bars(
        yf.Ticker(symbol).history(period="5d", interval="1h", auto_adjust=False, actions=False),
        symbol, intraday=True)}, max_age).get(key)
    return r.value if r else None


# Company info and earnings
def _info(symbol):
    info = yf.Ticker(symbol).info
    if not isinstance(info, dict) or len(info) < 3:
        raise Missing(symbol)
    return info


def info_many(symbols, max_age=900, wait=WAIT) -> dict:
    """{symbol: Yahoo's info dict}. Two requests per ticker, so cached for longer."""
    got = fetch_many({("info", s): lambda s=s: _info(s) for s in dict.fromkeys(symbols)}, max_age, wait)
    return {k[1]: r.value for k, r in got.items()}


def info(symbol, max_age=900) -> dict:
    return info_many([symbol], max_age).get(symbol) or {}


def next_earnings(calendar) -> str | None:
    """The next earnings date in yfinance's calendar, which holds plain dates"""
    raw = calendar.get("Earnings Date") if isinstance(calendar, dict) else None
    raw = raw if isinstance(raw, (list, tuple)) else [raw]
    days = []
    for d in raw:
        try:
            days.append(pd.Timestamp(d).date())
        except (TypeError, ValueError):
            continue
    days = [d for d in days if not pd.isna(d) and d >= today_et()]
    return min(days).isoformat() if days else None


def earnings_many(symbols, max_age=24 * 3600, wait=WAIT) -> dict:
    """{symbol: date text or None}. Tickers we couldn't ask about are left out."""
    jobs = {("earnings", s): lambda s=s: {"date": next_earnings(yf.Ticker(s).calendar)}
            for s in dict.fromkeys(symbols)}
    return {k[1]: r.value["date"] for k, r in fetch_many(jobs, max_age, wait).items()}


def statements(symbol) -> dict | None:
    """Quarterly income and cash flow tables, newest quarter first"""
    def load():
        t = yf.Ticker(symbol)
        income, cash = t.quarterly_income_stmt, t.quarterly_cashflow
        if income is None or income.empty:
            raise Missing(symbol)
        return {"income": income, "cash": cash}
    key = ("statements", symbol)
    r = fetch_many({key: load}, 12 * 3600).get(key)
    return r.value if r else None


# Options
def _check_refused(ticker, symbol):
    """yfinance shows a refused request as a ticker without options, so look at the answer itself"""
    r = ticker._data.get(url=f"https://query2.finance.yahoo.com/v7/finance/options/{symbol}")
    if getattr(r, "status_code", 200) in (401, 403):
        raise Refused(symbol)


def _expirations(symbol):
    ticker = yf.Ticker(symbol)
    dates = list(ticker.options)
    if not dates:
        _check_refused(ticker, symbol)
    return dates


def expirations_many(symbols, max_age=900) -> dict:
    """{symbol: list of dates as text}. The list is empty if there are no options.
    Tickers we couldn't ask about are left out.
    """
    got = fetch_many({("expirations", s): lambda s=s: _expirations(s) for s in dict.fromkeys(symbols)}, max_age)
    return {k[1]: r.value for k, r in got.items()}


def expirations(symbol):
    return expirations_many([symbol]).get(symbol)


def chains_many(pairs, max_age=300) -> dict:
    """{(symbol, expiration): chain with .calls and .puts}"""
    tickers = {s: yf.Ticker(s) for s, _ in pairs}      # shared, so expirations are only fetched once

    def load(s, d):
        try:
            c = tickers[s].option_chain(d)
        except ValueError:                             # no such date, or a refused request
            _check_refused(tickers[s], s)
            raise Missing(d) from None
        if c.calls is None or c.puts is None:
            raise Missing(d)
        return c
    got = fetch_many({("chain", s, d): lambda s=s, d=d: load(s, d) for s, d in dict.fromkeys(pairs)}, max_age)
    return {k[1:]: r.value for k, r in got.items()}
