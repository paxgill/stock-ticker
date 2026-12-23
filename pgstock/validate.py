"""Checks on everything that comes in from outside. Bad input raises ApiError."""
import math
import re
from datetime import date

from flask import request

SYMBOL_RE = re.compile(r"[A-Z0-9^][A-Z0-9.\-=^]{0,11}")
TIERS = ("Active Watch", "Core Hold", "Speculative")
RISKS = ("Conservative", "Moderate", "Aggressive")
HORIZONS = ("Short-term", "Swing", "Long-term")
ACTIONS = ("Buy", "Sell", "Short", "Cover")
MAX_ID = 2 ** 31 - 1          # what an Integer column holds in Postgres


class ApiError(Exception):
    """Becomes {"error": message, "code": code} with the right status"""
    STATUS = {"bad_input": 400, "not_found": 404, "rate_limited": 503, "provider_down": 503,
              "auth_required": 401, "forbidden_origin": 403, "conflict": 409}

    def __init__(self, message, code="bad_input", **extra):
        super().__init__(message)
        self.message, self.code, self.extra = message, code, extra
        self.status = self.STATUS[code]


def body() -> dict:
    """The JSON body as a dict. No body counts as an empty one."""
    if not request.get_data(cache=True):
        return {}
    try:
        data = request.get_json(silent=True, force=True)
    except RecursionError:           # thousands of nested brackets
        data = None
    if not isinstance(data, dict):
        raise ApiError("The request body has to be a JSON object.")
    return data


def symbol(value, max_len=12) -> str:
    s = str(value or "").strip().upper()
    if not s:
        raise ApiError("A ticker symbol is required.")
    if len(s) > max_len or not SYMBOL_RE.fullmatch(s):
        raise ApiError("That doesn't look like a ticker symbol.")
    return s


def symbols(value, limit=100) -> list:
    """A list of tickers without duplicates, keeping the order"""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError("Tickers have to be sent as a list.")
    out = list(dict.fromkeys(symbol(v) for v in value if v))
    if len(out) > limit:
        raise ApiError(f"That's more than {limit} tickers at once.")
    return out


def number(value, name, lo=None, hi=None, above=None, default=None, integer=False):
    """A finite number within limits. A missing value gives the default, or an error without one."""
    if value is None or value == "":
        if default is not None:
            return default
        raise ApiError(f"{name} is required.")
    try:
        if isinstance(value, bool):
            raise ValueError
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ApiError(f"{name} has to be a number.") from None
    if not math.isfinite(n):
        raise ApiError(f"{name} has to be a number.")
    if above is not None and n <= above:
        raise ApiError(f"{name} has to be more than {above:g}.")
    if lo is not None and n < lo:
        raise ApiError(f"{name} can't be less than {lo:g}.")
    if hi is not None and n > hi:
        raise ApiError(f"{name} can't be more than {hi:g}.")
    if integer:
        if n != int(n):
            raise ApiError(f"{name} has to be a whole number.")
        return int(n)
    return n


def day(value, name="Date", default=None):
    if not value:
        return default
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ApiError(f"{name} has to look like 2026-01-31.") from None
    if not 1900 <= d.year <= 2200:
        raise ApiError(f"{name} has to be a real trading date.")
    return d


def choice(value, options, name, default=None):
    """Matches one of the options, ignoring case"""
    if value is None or value == "":
        if default is not None:
            return default
        raise ApiError(f"{name} is required.")
    for o in options:
        if str(value).strip().lower() == o.lower():
            return o
    raise ApiError(f"{name} has to be one of: {', '.join(options)}.")


def _storable(value) -> str:
    """Databases refuse half of an emoji, and Postgres refuses zero bytes"""
    return str(value).encode("utf-8", "ignore").decode().replace("\x00", "")


def text(value, name, max_len=10_000) -> str:
    s = "" if value is None else _storable(value)
    if len(s) > max_len:
        raise ApiError(f"{name} is too long ({max_len} characters at most).")
    return s


def tags(value) -> str:
    """Tags as the comma-separated text stored in the database"""
    items = value if isinstance(value, list) else str(value or "").split(",")
    joined = ",".join(dict.fromkeys(t for t in (_storable(i).replace(",", " ").strip() for i in items) if t))
    if len(joined) > 255:
        raise ApiError("Too many tags (255 characters at most).")
    return joined


def flag(value) -> bool:
    return value is True or str(value).lower() in ("1", "true", "yes")


def profile_fields(d: dict, base: dict) -> dict:
    """Checks a strategy profile. Anything missing from d comes from base."""
    get = lambda k: d[k] if d.get(k) is not None else base[k]
    weight = {k: number(get(k), k.replace("_", " ").capitalize(), 0, 1)
              for k in ("ma_weight", "volume_weight", "rsi_weight", "momentum_weight")}
    total = sum(weight.values())
    if abs(total - 1.0) > 0.01:
        raise ApiError(f"Signal weights must sum to 100% (got {round(total * 100)}%)")
    out = {
        "name": text(get("name"), "Name", 100).strip() or "New Profile",
        "risk_tolerance": choice(get("risk_tolerance"), RISKS, "Risk tolerance"),
        "horizon": choice(get("horizon"), HORIZONS, "Horizon"),
        **weight,
        "volume_spike_threshold": number(get("volume_spike_threshold"), "Volume threshold", 0.1, 20),
        "rsi_overbought": number(get("rsi_overbought"), "RSI Overbought", 0, 100),
        "rsi_oversold": number(get("rsi_oversold"), "RSI Oversold", 0, 100),
        "momentum_days": number(get("momentum_days"), "Momentum days", 1, 250, integer=True),
        "max_trades_per_day": number(get("max_trades_per_day"), "Max trades per day", 0, 1000, integer=True),
    }
    if out["rsi_oversold"] >= out["rsi_overbought"]:
        raise ApiError("RSI Oversold must be less than RSI Overbought")
    return out
