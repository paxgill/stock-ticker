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
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from urllib.parse import quote as quote_url
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from yfinance.data import YfData
from yfinance.exceptions import YFRateLimitError, YFTickerMissingError

from . import gaps
from .indicators import full_day_volume

log = logging.getLogger(__name__)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
yf.config.debug.hide_exceptions = False      # we want to know why something failed

NY = ZoneInfo("America/New_York")
SPAN_DAYS = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653, "max": 99999}
WAIT = 25                 # seconds a request waits for Yahoo before giving up on it
KEEP = 24 * 3600          # how long old data stays usable as a stale fallback
FULL_AGAIN = 3600         # bars kept current with quotes are fetched whole again after this,
FULL_AT_ONCE = 6          # a few at a time in the background,
FULL_LIMIT = 3 * 3600     # and never go longer than this without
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
    full_at: datetime | None = None      # for bars: when all of them came from Yahoo, not only the last

    @property
    def age(self) -> float:
        return (datetime.now(timezone.utc) - self.fetched_at).total_seconds()

    @property
    def full_age(self) -> float:
        return (datetime.now(timezone.utc) - (self.full_at or self.fetched_at)).total_seconds()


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
_first = ThreadPoolExecutor(max_workers=2, thread_name_prefix="yahoo-first")     # doesn't queue behind 60 histories
_lock = threading.Lock()
_cache: dict = {}         # key -> Result, or Missing with a time
_running: dict = {}       # key -> Future


def reset():
    """Forget everything. For tests."""
    with _lock:
        _cache.clear()
        _running.clear()
    _hour_bars.clear()
    provider.reset()


NO_SESSION = ("daily", "hourly", "spark")         # kinds of requests that work without one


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
        if _is_refusal(e) and needs_session:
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
            _running[key] = (_first if key[0] == "spark" else _pool).submit(_work, key, fn)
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


# Current quotes
API = "https://query1.finance.yahoo.com"


def _quotes(symbols) -> dict:
    data = YfData().get_raw_json(f"{API}/v7/finance/quote", params={"symbols": ",".join(symbols), "formatted": "false"})
    return {row["symbol"]: row for row in data["quoteResponse"]["result"]}


def live_many(symbols, max_age=300, wait=WAIT) -> dict:
    """{symbol: Result with Yahoo's current quote}. One request for up to 100 tickers.

    Tickers without an answer are left out. There are no old quotes in here.
    """
    symbols = list(dict.fromkeys(symbols))
    with _lock:
        have = {s: _cache.get(("live", s)) for s in symbols}
    out = {s: r for s, r in have.items() if r is not None and r.age < max_age}
    want = [s for s in symbols if s not in out]
    jobs = {("quotes", *part): lambda part=part: _quotes(part)
            for part in (want[i:i + 100] for i in range(0, len(want), 100))}
    got = fetch_many(jobs, max_age, wait)
    with _lock:
        for key, r in got.items():
            _cache.pop(key, None)              # kept per ticker instead
            if not r.stale:
                for s, quote in r.value.items():
                    _cache[("live", s)] = out[s] = Result(quote, r.fetched_at)
    return {s: out[s] for s in symbols if s in out}


def _spark(symbols) -> dict:
    data = YfData().get_raw_json(f"{API}/v7/finance/spark", params={"symbols": ",".join(symbols), "range": "5d", "interval": "1d"})
    return {row["symbol"]: row["response"][0] for row in data["spark"]["result"] if row.get("response")}


def _price_now(spark) -> dict | None:
    """Price and change since the close before it, or None if the answer doesn't have both.

    The change is Yahoo's own. The closes that come along can have a day missing without a sign of it.
    """
    try:
        meta = spark["meta"]
        head = gaps.header(meta)
        before = head.before
        if meta.get("instrumentType") == "CRYPTOCURRENCY":
            day = lambda t: pd.Timestamp(t, unit="s", tz="UTC").tz_convert(meta["exchangeTimezoneName"]).date()
            closes = {day(t): c for t, c in zip(spark["timestamp"], spark["indicators"]["quote"][0]["close"]) if c}
            before = closes.get(head.day - pd.Timedelta(days=1).to_pytimedelta())
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return None
    if not before:
        return None
    return {"price": head.price, "change": head.price - before, "pct_change": (head.price / before - 1) * 100, "day": head.day,
            "currency": meta.get("currency") or "USD", **_out_of_hours(meta, head.price)}


def out_of_hours() -> bool:
    """If New York could be trading before or after hours. Nothing is asked for the rest of the day."""
    now = now_et()
    return now.weekday() < 5 and (4 <= now.hour < 20) and not (9, 30) <= (now.hour, now.minute) < (16, 0)


def _out_of_hours(meta, close) -> dict:
    """The pre-market or after hours price, if it's that time and somebody traded"""
    try:
        late, hours, now = float(meta["fulldayPrice"]), meta["currentTradingPeriod"], time.time()
        for name in ("pre", "post"):
            if hours[name]["start"] <= now < hours[name]["end"] and 0 < late < float("inf") and late != close:
                return {name: late}
    except (KeyError, TypeError, ValueError):
        pass
    return {}


def prices_now(symbols, max_age=60, wait=8) -> dict:
    """{symbol: Result with today's price and change}, one request for every 20 tickers and no session.

    That's all it has. Everything else about a stock needs its history, one request each.
    """
    symbols = list(dict.fromkeys(symbols))
    parts = [tuple(symbols[i:i + 20]) for i in range(0, len(symbols), 20)]      # Yahoo refuses more than 20
    out = {}
    for r in fetch_many({("spark", *p): lambda p=p: _spark(p) for p in parts}, max_age, wait).values():
        if not r.stale:
            out.update({s: Result(now, r.fetched_at) for s, x in r.value.items() if (now := _price_now(x))})
    return out


def has_bars(symbol) -> bool:
    """True if a refresh only needs a quote, because the history is already here"""
    with _lock:
        return any(r is not None and r.value is not None and r.full_age < FULL_LIMIT
                   for r in (_cache.get(("daily", symbol, span)) for span in SPAN_DAYS))


# Prices
@dataclass(frozen=True)
class About:
    """What a table of bars is about. It travels with them, in bars.attrs["about"]."""
    currency: str = "USD"
    kind: str = ""                  # EQUITY, ETF, INDEX, CRYPTOCURRENCY...
    day: object = None              # the exchange's current or latest session, and when it
    opens: float = 0.0              # starts and ends, in seconds since 1970
    closes: float = 0.0
    splits: tuple = ()              # (date, new shares for each old one)
    before: float | None = None     # the close before the last bar, by Yahoo's own count
    rebuilt: tuple = ()             # days Yahoo left out that were put together from the hourly bars
    lost: tuple = ()                # days it left out that couldn't be

    def __deepcopy__(self, memo):   # pandas copies attrs a lot, and this can't change anyway
        return self


def about(bars) -> About:
    return bars.attrs.get("about") or About()


def _about(df, meta) -> About:
    meta = meta if hasattr(meta, "get") else {}
    splits = df["Stock Splits"][df["Stock Splits"] > 0] if "Stock Splits" in df.columns else {}
    out = {"currency": meta.get("currency") or "USD", "kind": meta.get("instrumentType") or "",
           "splits": tuple((d.date(), float(r)) for d, r in splits.items())}
    try:
        now = meta["currentTradingPeriod"]["regular"]
        opens, closes = (x if isinstance(x, pd.Timestamp) else pd.Timestamp(x, unit="s", tz=meta["exchangeTimezoneName"])
                         for x in (now["start"], now["end"]))
        out.update(day=opens.date(), opens=opens.timestamp(), closes=closes.timestamp())
    except (KeyError, TypeError, ValueError):
        pass
    return About(**out)


def day_change(bars) -> tuple:
    """(change, percent) of the last bar. Everything that shows a day's change uses this.

    It goes by Yahoo's own previous close. The bar before the last one isn't always the day before.
    """
    raw = bars["CloseRaw"] if "CloseRaw" in bars.columns else bars["Close"]
    if len(raw) < 2:
        return 0.0, 0.0
    now, before = float(raw.iloc[-1]), about(bars).before or float(raw.iloc[-2])
    return now - before, (now / before - 1) * 100


def gap_note(bars) -> str | None:
    """Says so if a day is still missing"""
    lost = about(bars).lost
    if not lost:
        return None
    names = " and ".join(f"{d:%B} {d.day}" for d in lost)
    return f"Yahoo has no prices for {names}, so the averages and signals are missing {'that day' if len(lost) == 1 else 'those days'}."


def session_share(bars, at=None) -> float:
    """How much of the last bar's session was over at that time, 0 to 1. 1 if we can't tell."""
    a = about(bars)
    if not a.closes > a.opens or a.day != bars.index[-1].date():
        return 1.0
    at = (at or datetime.now(timezone.utc)).timestamp()
    return min(1.0, max(0.0, (at - a.opens) / (a.closes - a.opens)))


def closing_hour(bars) -> float | None:
    """The hour the exchange closes, in UTC. 24 for crypto."""
    a = about(bars)
    return (a.closes % 86400) / 3600 if a.closes else None


def risk_free(default: float) -> float:
    """Yearly rate of 13-week Treasury bills, as a decimal"""
    got = daily_many(["^IRX"], "1mo", max_age=12 * 3600, wait=5).get("^IRX")
    rate = float(got.value["Close"].iloc[-1]) / 100 if got else default
    return rate if 0 <= rate < 0.25 else default


def full_day(bars, at=None):
    """The bars with today's volume scaled up to a whole day, if today isn't over.

    Not for crypto. Yahoo's volume there is always the last 24 hours.
    """
    share = session_share(bars, at)
    if share >= 1 or about(bars).kind == "CRYPTOCURRENCY":
        return bars
    return bars.assign(Volume=full_day_volume(bars["Volume"], share))


def usd_rates(currencies, max_age=3600) -> dict:
    """{currency: daily dollars for one of them, oldest first}. Prices in London are in pence (GBp)."""
    minor = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}
    want = {c: minor.get(c, c) for c in currencies if c and c != "USD"}
    got = daily_many([f"{c}USD=X" for c in set(want.values())], "2y", max_age) if want else {}
    return {c: got[f"{full}USD=X"].value["Close"] * (0.01 if c in minor else 1) for c, full in want.items() if f"{full}USD=X" in got}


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
    """Adjusted Open/High/Low/Close, Volume, and CloseRaw (the price before
    dividends were taken out. It is still adjusted for splits).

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
        index = index.tz_localize(None)              # the exchange's own time, so Tokyo's Tuesday stays a Tuesday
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


def fill_missing_days(df):
    """Yahoo leaves out yesterday for crypto until well into today, and then today's change covers
    two days. Crypto never closes, so the missing close is the next day's open.
    """
    if df.empty or not {"Open", "Close"}.issubset(df.columns):
        return df
    df = df[df["Close"].notna()]
    full = df.reindex(pd.date_range(df.index[0], df.index[-1], freq="D"))
    gaps = full["Close"].isna() & full["Open"].shift(-1).notna() & full["Close"].shift(1).notna()
    if not gaps.any():
        return df
    opens, closes = full["Close"].shift(1)[gaps], full["Open"].shift(-1)[gaps]
    for col, v in (("Open", opens), ("High", opens.combine(closes, max)), ("Low", opens.combine(closes, min)),
                   ("Close", closes), ("Adj Close", closes), ("Volume", full["Volume"].shift(1)[gaps])):
        if col in full.columns:
            full.loc[gaps, col] = v
    return full[full["Close"].notna()]


def _bars(symbol, span, interval):
    ticker = yf.Ticker(symbol)
    daily = interval == "1d"
    df = ticker.history(period=span, interval=interval, auto_adjust=False, actions=daily, keepna=daily)
    if df.empty or "Close" not in df.columns:
        raise Missing("no prices")
    meta = ticker.history_metadata
    if not daily and pd.isna(df["Close"].iloc[-1]):
        df = fill_last_close(df, meta)
    info = _about(df, meta)
    if daily and hasattr(meta, "get"):
        df, rebuilt, lost = gaps.mend(df, meta, lambda: _hours(symbol))
        gaps.clash(df, meta)
        head = gaps.header(meta)
        good = df["Close"].dropna()
        before = head.before if head and len(good) and good.index[-1].date() == head.day else None
        # Yahoo's percent has three decimals. If the bar is that close to it, the bar is more exact.
        if before and len(good) > 1 and gaps.off(float(good.iloc[-2]), before) < 0.002:
            before = float(good.iloc[-2])
        info = replace(info, before=before, rebuilt=rebuilt, lost=lost)
    if info.kind == "CRYPTOCURRENCY" and interval == "1d":
        df = fill_missing_days(df)
    bars = clean_bars(df, symbol, intraday=interval != "1d")
    bars.attrs["about"] = info
    return bars


_hour_bars: dict = {}      # symbol -> (day, hourly bars). A gap stays for days and every range has it.


def _hours(symbol):
    """Hourly bars of the last month, for a day that's missing. One request per ticker and hour."""
    now = datetime.now(NY).replace(minute=0, second=0, microsecond=0)
    have = _hour_bars.get(symbol)
    if have is None or have[0] != now:
        have = now, yf.Ticker(symbol).history(period="1mo", interval="1h", auto_adjust=False, actions=False)
        if len(_hour_bars) > 200:
            _hour_bars.clear()
        _hour_bars[symbol] = have
    return have[1]                       # not from the dict, another thread may have just cleared it


def _daily_bars(symbol, span):
    return _bars(symbol, span, "1d")


def with_quote(bars, quote):
    """The bars with the last day brought up to date, or None if the quote doesn't fit onto them.

    It has to be for the same day, and agree on the close before it. A new day, a split or a
    missing bar all fail that, and then the whole history has to be fetched.
    """
    try:
        day = pd.Timestamp(quote["regularMarketTime"], unit="s", tz="UTC").tz_convert(quote["exchangeTimezoneName"]).date()
        price, before = float(quote["regularMarketPrice"]), float(quote["regularMarketPreviousClose"])
        new = [float(quote[f"regularMarket{k}"]) for k in ("Open", "DayHigh", "DayLow")]
        volume = float(quote["regularMarketVolume"])
    except (KeyError, TypeError, ValueError):
        return None
    if len(bars) < 2 or day != bars.index[-1].date() or not all(0 < v < float("inf") for v in (price, before, *new)) or not volume >= 0:
        return None
    if abs(bars["CloseRaw"].iloc[-2] / before - 1) > 0.0005:
        return None
    factor = bars["Close"].iloc[-1] / bars["CloseRaw"].iloc[-1]
    out = bars.copy()
    out.iloc[-1] = [*(v * factor for v in (*new, price)), volume, price]
    out.attrs["about"] = replace(about(bars), before=before)
    return out


def _bars_job(symbol, span):
    return lambda: _daily_bars(symbol, span)


def _top_up(symbols, span, max_age, wait):
    """Brings bars we already have up to date with one request for all of them, not one each"""
    lengths = [span, *(x for x in ("5y", "10y", "max") if SPAN_DAYS[x] > SPAN_DAYS[span])]
    due = {}
    with _lock:
        for s in symbols:
            have = {(k := ("daily", s, x)): _cache[k] for x in lengths if ("daily", s, x) in _cache}
            have = {k: r for k, r in have.items() if r.value is not None}
            if have and min(r.age for r in have.values()) >= max_age:
                key = min(have, key=lambda k: have[k].full_age)
                if have[key].full_age < FULL_LIMIT:
                    due[s] = (key, have[key])
    if not due:
        return
    quotes, again = live_many(due, max_age, wait), []
    for s, (key, old) in due.items():
        bars = with_quote(old.value, quotes[s].value) if s in quotes else None
        if bars is None:
            continue
        with _lock:
            if _cache.get(key) is old:
                _cache[key] = Result(bars, quotes[s].fetched_at, full_at=old.full_at or old.fetched_at)
        if old.full_age > FULL_AGAIN:
            again.append((old.full_age, key))
    # Dividends change the older bars too, and quotes don't say so
    for _, key in sorted(again, reverse=True)[:FULL_AT_ONCE]:
        _start(key, _bars_job(key[1], key[2]), 0)


def _slice(df, span):
    return df[df.index >= df.index[-1] - pd.Timedelta(days=SPAN_DAYS[span])]


def daily_many(symbols, span="2y", max_age=300, wait=WAIT) -> dict:
    """{symbol: Result with a table of daily bars}. Tickers that failed are left out."""
    out, jobs = {}, {}
    symbols = list(dict.fromkeys(symbols))
    _top_up(symbols, span, max_age, wait)
    for s in symbols:
        for longer in ("5y", "10y", "max"):        # a longer history already has this one in it
            if SPAN_DAYS[longer] > SPAN_DAYS[span]:
                with _lock:
                    hit = _cache.get(("daily", s, longer))
                if hit is not None and hit.value is not None and hit.age < max_age:
                    out[s] = Result(_slice(hit.value, span), hit.fetched_at)
                    break
        else:
            jobs[("daily", s, span)] = _bars_job(s, span)
    out.update({k[1]: r for k, r in fetch_many(jobs, max_age, wait).items()})
    return out


def daily(symbol, span="2y", max_age=300):
    """Daily bars for one ticker, or None"""
    r = daily_many([symbol], span, max_age).get(symbol)
    return r.value if r else None


def hourly(symbol, max_age=300):
    """Hourly bars for the last 5 trading days, or None"""
    key = ("hourly", symbol)
    r = fetch_many({key: lambda: _bars(symbol, "5d", "1h")}, max_age).get(key)
    return r.value if r else None


# Company info and earnings
def _info(symbol):
    # The dashboard has usually asked for everything in here already
    with _lock:
        extras, live = _cache.get(("extras", symbol)), _cache.get(("live", symbol))
    if extras and extras.value and extras.age < 24 * 3600 and live and live.age < 900:
        return {**extras.value["company"], **{k: v for k, v in live.value.items() if v is not None}}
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


def _extras(symbol):
    data = YfData().get_raw_json(f"{API}/v10/finance/quoteSummary/{quote_url(symbol)}", params={
        "modules": "calendarEvents,financialData,quoteType,defaultKeyStatistics,assetProfile,summaryDetail", "corsDomain": "finance.yahoo.com",
        "formatted": "false", "symbol": symbol})
    found = data["quoteSummary"]["result"]
    if not found:
        raise Missing(symbol)
    times = ((found[0].get("calendarEvents") or {}).get("earnings") or {}).get("earningsDate") or []
    company = {k: v for name, part in found[0].items() if name != "calendarEvents" and isinstance(part, dict)
               for k, v in part.items() if v is not None and k != "companyOfficers"}
    return {"date": next_earnings({"Earnings Date": [datetime.fromtimestamp(t, NY).date() for t in times]}),
            "short": company.get("shortPercentOfFloat"), "company": company}


def extras_many(symbols, max_age=24 * 3600, wait=WAIT) -> dict:
    """{symbol: {date: next earnings as text or None, short: short interest or None,
    company: Yahoo's fields about it that change slowly}}, one request each. Tickers we couldn't ask about are left out.
    """
    got = fetch_many({("extras", s): lambda s=s: _extras(s) for s in dict.fromkeys(symbols)}, max_age, wait)
    return {k[1]: r.value for k, r in got.items()}


def earnings_many(symbols, max_age=24 * 3600, wait=WAIT) -> dict:
    """{symbol: date text or None}. Tickers we couldn't ask about are left out."""
    return {s: x["date"] for s, x in extras_many(symbols, max_age, wait).items()}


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
Chain = namedtuple("Chain", ["calls", "puts"])
CHAIN_COLUMNS = ["strike", "lastPrice", "bid", "ask", "volume", "openInterest", "impliedVolatility", "inTheMoney"]


def _options(symbol, expiration=None):
    """(every expiration, {expiration: chain}). Yahoo sends all the dates with one chain, by default the first."""
    when = int(pd.Timestamp(expiration, tz="UTC").timestamp()) if expiration else None
    r = YfData().get(f"{API}/v7/finance/options/{quote_url(symbol)}", params={"date": when} if when else None)
    if getattr(r, "status_code", 200) in (401, 403):
        raise Refused(symbol)              # not the same as a ticker without options
    if getattr(r, "status_code", 200) >= 400:
        r.raise_for_status()
    found = ((r.json().get("optionChain") or {}).get("result") or [{}])[0]
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).date().isoformat()
    chains = {day(o["expirationDate"]): Chain(*(pd.DataFrame(o.get(side) or [], columns=CHAIN_COLUMNS) for side in ("calls", "puts")))
              for o in found.get("options") or [] if o.get("expirationDate")}
    return [day(t) for t in found.get("expirationDates") or []], chains


def _expirations(symbol):
    dates, chains = _options(symbol)
    with _lock:
        for d, chain in chains.items():        # came along, so it doesn't have to be asked for again
            _cache[("chain", symbol, d)] = Result(chain, datetime.now(timezone.utc))
    return dates


def expirations_many(symbols, max_age=900) -> dict:
    """{symbol: list of dates as text}. The list is empty if there are no options.
    Tickers we couldn't ask about are left out.
    """
    got = fetch_many({("expirations", s): lambda s=s: _expirations(s) for s in dict.fromkeys(symbols)}, max_age)
    return {k[1]: r.value for k, r in got.items()}


def expirations(symbol):
    return expirations_many([symbol]).get(symbol)


def _chain(symbol, expiration):
    dates, chains = _options(symbol, expiration)
    if expiration not in dates or expiration not in chains:
        raise Missing(expiration)
    return chains[expiration]


def chains_many(pairs, max_age=300) -> dict:
    """{(symbol, expiration): chain with .calls and .puts}, one request each"""
    got = fetch_many({("chain", s, d): lambda s=s, d=d: _chain(s, d) for s, d in dict.fromkeys(pairs)}, max_age)
    return {k[1:]: r.value for k, r in got.items()}
