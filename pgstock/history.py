"""Fetches prices for the scoreboard and time machine, and saves the daily signals"""
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from . import market
from . import snapshots as snap
from .models import AnalysisProfile, PricesDaily, SignalSnapshot, WatchlistItem, db
from .presets import DEFAULT_PROFILE, preset_to_profile
from .signals import replay_signals

SETTLED = 300             # seconds after the bell until the closing price is final


def active_profile() -> dict:
    p = AnalysisProfile.query.filter_by(is_active=True).first()
    return p.to_dict() if p else DEFAULT_PROFILE.copy()


def resolve_profile(profile_id=None, preset_key=None):
    """(profile, profile_id, preset_key) for a request, or three Nones if it doesn't exist"""
    if preset_key:
        p = preset_to_profile(preset_key)
        return (p, None, preset_key) if p else (None, None, None)
    if profile_id:
        row = db.session.get(AnalysisProfile, profile_id)
    else:
        row = AnalysisProfile.query.filter_by(is_active=True).first()
        if row is None:
            return DEFAULT_PROFILE.copy(), None, None
    return (row.to_dict(), row.id, None) if row else (None, None, None)


def finished(bars):
    """Drops bars that aren't final: today's until the close, and tomorrow's, which Asian markets
    and crypto already have in the evening.
    """
    now, a = market.now_et(), market.about(bars)
    if a.day == bars.index[-1].date() and a.closes:          # knows about half days and other countries
        return bars if now.timestamp() >= a.closes + SETTLED else bars[:-1]
    last = now.date() if (now.hour, now.minute) >= (16, 5) else now.date() - timedelta(days=1)
    return bars[bars.index.date <= last]


def closed_bars(symbols, span="2y", max_age=1800) -> dict:
    """{symbol: daily bars with final closes}"""
    got = market.daily_many(symbols, span, max_age)
    early = [s for s, r in got.items() if _too_early(r)]
    if early:                    # from before the bell, and it has rung since
        got.update(market.daily_many(early, span, max_age=30))
    # If Yahoo didn't answer the second time, that last price isn't the close
    got = {s: r.value[:-1] if _too_early(r) else finished(r.value) for s, r in got.items()}
    return {s: b for s, b in got.items() if len(b)}


def _too_early(r) -> bool:
    """True if today's session is over by now, but wasn't when these bars were fetched"""
    a, now = market.about(r.value), market.now_et().timestamp()
    return a.day == r.value.index[-1].date() and now - r.age < a.closes + SETTLED <= now


def refresh_prices(symbols):
    """Saves any daily prices the database doesn't have yet"""
    for s, bars in closed_bars(symbols).items():
        newest = db.session.query(db.func.max(PricesDaily.d)).filter(PricesDaily.symbol == s).scalar()
        if newest is None or newest < bars.index[-1].date():
            snap.upsert_prices(s, bars)


def benchmark_prices() -> list:
    refresh_prices(["SPY"])
    return snap.prices_list("SPY")


def capture_live_snapshots() -> int:
    """Saves today's signal for each ticker in the watchlist. Nothing on a market holiday."""
    profile, pid, preset = resolve_profile()
    pkey = snap.profile_key(pid, preset)
    today = market.today_et()
    symbols = [w.symbol for w in WatchlistItem.query.all()]
    bars = closed_bars(symbols, max_age=300)
    written = 0
    for s, df in bars.items():
        # Crypto's day ends at midnight UTC, so its last finished one can be yesterday
        day = df.index[-1].date()
        if day != today and not (market.about(df).kind == "CRYPTOCURRENCY" and (today - day).days == 1):
            continue
        snap.upsert_prices(s, df)
        rec = next(iter(replay_signals(s, df, profile, as_of=day)), None)
        if not rec or rec["analysis"] is None:
            continue
        if SignalSnapshot.query.filter_by(symbol=s, snapshot_date=day, profile_key=pkey).first():
            continue
        db.session.add(SignalSnapshot(
            symbol=s, snapshot_date=day, signal=rec["signal"], confidence=rec["confidence"],
            signed_score=rec["signed_score"], regime=rec["regime"], price_close_adj=rec["price_close_adj"],
            price_close_raw=rec["price_close_raw"], price_next_open_adj=None, had_ma200=rec["had_ma200"],
            profile_id=pid, preset_key=preset, profile_key=pkey, source="live", matured_through=0))
        try:
            db.session.commit()
            written += 1
        except IntegrityError:
            db.session.rollback()          # another process saved it first
    for s in bars:
        snap.mature_symbol(s)
    return written
