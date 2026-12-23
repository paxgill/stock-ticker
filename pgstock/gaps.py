"""Finds and rebuilds trading days that Yahoo leaves out of its daily bars.

On 23 December 2026 the bars went from the 21st straight to the 23rd, for every US stock. The day
before had been blank, then it was gone. NVDA showed -4.8% when it was down 0.3%, and every average
was a day short. The header of the same answer had the right change all along, so the displayed
change comes from there, and the missing day is put together from it and the hourly bars.
"""
import logging
from dataclasses import dataclass
from functools import lru_cache

import pandas as pd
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
    sunday_to_monday,
)

log = logging.getLogger(__name__)
RECENT = 10            # sessions to look back. Yahoo fills older gaps by itself.
FIELDS = ("Open", "High", "Low", "Close")


class _NYSE(AbstractHolidayCalendar):
    rules = [Holiday("New Year", month=1, day=1, observance=sunday_to_monday), USMartinLutherKingJr, USPresidentsDay, GoodFriday,
             USMemorialDay, Holiday("Juneteenth", month=6, day=19, observance=nearest_workday),
             Holiday("July 4", month=7, day=4, observance=nearest_workday), USLaborDay, USThanksgivingDay,
             Holiday("Christmas", month=12, day=25, observance=nearest_workday)]


@lru_cache(maxsize=16)
def _sessions(first, last) -> frozenset:
    days = pd.bdate_range(first, last)
    return frozenset(d.date() for d in days[~days.isin(_NYSE().holidays(first, last))])


@dataclass(frozen=True)
class Header:
    """The latest price in Yahoo's header, the day it's from and the close before it"""
    day: object
    price: float
    before: float | None
    pct: float | None


def header(meta) -> Header | None:
    try:
        when, zone, price = meta["regularMarketTime"], meta["exchangeTimezoneName"], float(meta["regularMarketPrice"])
        when = when if isinstance(when, pd.Timestamp) else pd.Timestamp(when, unit="s", tz="UTC")
        day = when.tz_convert(zone).date()
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if not 0 < price < float("inf"):
        return None
    pct = meta.get("regularMarketChangePercent")
    # Crypto's is over the last 24 hours. Its days end at midnight UTC and none is ever a holiday.
    if meta.get("instrumentType") == "CRYPTOCURRENCY" or isinstance(pct, bool) or not isinstance(pct, (int, float)) or not -100 < pct < 1e6:
        return Header(day, price, None, None)
    return Header(day, price, price / (1 + pct / 100), float(pct))


def off(a, b) -> float:
    """How far apart two closes are, in percent"""
    return abs(a / b - 1) * 100 if a and b else 0.0


def suspects(df, meta, head) -> tuple:
    """(days that are blank or not there, whether a day is missing that we can't name)"""
    df = df.tail(3 * RECENT)
    days = [t.date() for t in df.index]
    blank = {d for d, c in zip(days[-RECENT:], df["Close"].iloc[-RECENT:]) if pd.isna(c)}
    known = [d for d, c in zip(days, df["Close"]) if not pd.isna(c)]
    if not known or meta.get("instrumentType") == "CRYPTOCURRENCY":
        return set(), False
    out, last = set(blank), max(known[-1], head.day if head else known[-1])
    if meta.get("exchangeTimezoneName") == "America/New_York" and meta.get("instrumentType") in ("EQUITY", "ETF", "INDEX"):
        first = known[-RECENT:][0]
        out |= {d for d in _sessions(first, last) if d not in known}
    if head and head.day > known[-1]:
        out.add(head.day)
    if head:
        out = {d for d in out if d <= head.day}            # a blank row for a day that hasn't started
    earlier = [float(c) for d, c in zip(days, df["Close"]) if head and d < head.day and not pd.isna(c)]
    unnamed = bool(head and head.before and earlier and off(earlier[-1], head.before) > 0.05) and not any(d < head.day for d in out)
    return out, unnamed


def _by_day(hourly) -> dict:
    if hourly is None or hourly.empty:
        return {}
    good = hourly[hourly["Close"].notna()]
    return {day: {"Open": float(g["Open"].iloc[0]), "High": float(g["High"].max()), "Low": float(g["Low"].min()),
                  "Close": float(g["Close"].iloc[-1]), "Volume": float(g["Volume"].sum())} for day, g in good.groupby(good.index.date)}


def mend(df, meta, hourly):
    """(bars with the missing days put back, days that were rebuilt, days that couldn't be).

    hourly is a function that fetches hourly bars. It's only called when something is missing.
    """
    head = header(meta)
    if head and len(df) and df.index[-1].date() == head.day and pd.isna(df["Close"].iloc[-1]) and df["Open"].iloc[-1] > 0:
        # Every evening for a while: only the close is blank, and the header has it
        df = df.copy()
        for col in ("Close", "Adj Close"):
            if col in df.columns:
                df.loc[df.index[-1], col] = head.price
    wanted, unnamed = suspects(df, meta, head)
    if not wanted and not unnamed:
        return df, (), ()
    try:
        found = _by_day(hourly())
    except Exception as e:          # the change is still right without it
        log.info("No hourly bars to rebuild a day from: %r", e)
        found = {}
    df = df.astype({"Volume": float}) if "Volume" in df.columns else df.copy()
    known, scale = {t.date() for t, c in zip(df.index, df["Close"]) if not pd.isna(c)}, _volume_scale(df, found)
    if unnamed:
        wanted |= {d for d in found if max((k for k in known if k < head.day), default=head.day) < d < head.day}
    before_day = max((d for d in wanted | known if head and d < head.day), default=None)
    rebuilt, lost = [], []
    for day in sorted(wanted):
        earlier = [(t, float(c)) for t, c in zip(df.index, df["Close"]) if t.date() < day and not pd.isna(c)]
        row = dict(found.get(day) or {})
        close = head.price if head and day == head.day else head.before if head and day == before_day else None
        blank = any(t.date() == day for t in df.index)
        if row:
            row["Volume"] *= scale
        else:
            agrees = head and head.before and earlier and off(earlier[-1][1], head.before) <= 0.05
            if not blank and day != getattr(head, "day", None) and agrees and day == before_day:
                continue                # the close before it is still the last one, so the market was shut
            if close is None:
                if blank or found == {}:
                    lost.append(day)
                continue                # hourly bars without that day: it was closed
            start = earlier[-1][1] if earlier else close
            row = {"Open": start, "High": max(start, close), "Low": min(start, close),
                   # Unknown. A normal day keeps the volume averages where they were.
                   "Volume": float(df["Volume"].dropna().tail(20).median()) if "Volume" in df.columns else 0.0}
        if close is not None:
            row["Close"] = close
        if head and day == head.day:
            for col, key in (("High", "regularMarketDayHigh"), ("Low", "regularMarketDayLow"), ("Volume", "regularMarketVolume")):
                v = meta.get(key)
                row[col] = float(v) if isinstance(v, (int, float)) and v > 0 else row[col]
        row["High"], row["Low"] = max(row["High"], row["Close"]), min(row["Low"], row["Close"])
        at = pd.Timestamp(day).tz_localize(df.index.tz) if df.index.tz is not None else pd.Timestamp(day)
        full = {c: float("nan") for c in df.columns} | {"Dividends": 0.0, "Stock Splits": 0.0} | row
        if "Adj Close" in df.columns:
            full["Adj Close"] = row["Close"] * _factor(df, day)
        df.loc[at] = pd.Series(full).reindex(df.columns)
        df = df.sort_index()
        rebuilt.append(day)
    if rebuilt or lost:
        log.warning("%s: Yahoo left out %s. Rebuilt: %s", meta.get("symbol"), ", ".join(map(str, sorted(wanted))),
                    ", ".join(map(str, rebuilt)) or "none")
    return df, tuple(rebuilt), tuple(lost)


def _volume_scale(df, found) -> float:
    """Hourly bars leave out the opening and closing auctions, often a third of the day's volume"""
    if "Volume" not in df.columns:
        return 1.0
    both = [v / found[t.date()]["Volume"] for t, v in df["Volume"].tail(RECENT).items() if v > 0 and found.get(t.date(), {}).get("Volume")]
    return float(pd.Series(both[:-1] or both).median()) if both else 1.0         # not today's, it isn't over


def _factor(df, day) -> float:
    """What dividends paid later take off a close of that day"""
    good = df[df["Close"].notna() & df["Adj Close"].notna()]
    before, after = good[[t.date() < day for t in good.index]], good[[t.date() > day for t in good.index]]
    ex = "Dividends" in df.columns and len(after) and after["Dividends"].iloc[0] > 0
    # The day before a dividend is lowered by it, like the days before that
    row = before.iloc[-1] if len(before) and ex else after.iloc[0] if len(after) else None
    return float(row["Adj Close"] / row["Close"]) if row is not None else 1.0


def clash(df, meta) -> bool:
    """Logs it if the last two bars still give another change than Yahoo does. The display goes by Yahoo's."""
    head = header(meta)
    good = df[df["Close"].notna()]
    if not head or head.before is None or len(good) < 2 or good.index[-1].date() != head.day:
        return False
    ours = (float(good["Close"].iloc[-1]) / float(good["Close"].iloc[-2]) - 1) * 100
    if abs(ours - head.pct) <= 0.15:
        return False
    log.warning("%s: the bars say %+.2f%% and Yahoo says %+.2f%%. Using Yahoo's.", meta.get("symbol"), ours, head.pct)
    return True
