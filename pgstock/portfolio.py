"""FIFO P&L for the trade journal.

A trade is {action, shares, price, date}. Longs and shorts are kept apart: Buy opens
a long and Sell closes the oldest one, Short opens a short and Cover closes it. Lots
are [shares, price], and closing more than is open leaves the extra out.
"""
from __future__ import annotations

from collections import deque

EPS = 1e-9
OPENS = {"buy": "long", "short": "short"}
CLOSES = {"sell": "long", "cover": "short"}


def _ordered(trades: list) -> list:
    return sorted(trades, key=lambda t: (str(t.get("date") or ""), t.get("id") or 0))


def _close(lots: deque, shares: float, price: float, side: str) -> tuple[float, float]:
    """Uses up the oldest lots. Returns (P&L, shares actually closed)."""
    left, pnl = float(shares), 0.0
    while left > EPS and lots:
        lot = lots[0]
        take = min(lot[0], left)
        pnl += take * (price - lot[1] if side == "long" else lot[1] - price)
        lot[0] -= take
        left -= take
        if lot[0] <= EPS:
            lots.popleft()
    return pnl, shares - left


def build_book(trades: list) -> dict:
    """Open lots after all the trades: {"long": lots, "short": lots}"""
    book = {"long": deque(), "short": deque()}
    for t in _ordered(trades):
        action = str(t.get("action", "")).lower()
        shares = float(t.get("shares") or 0)
        price = float(t.get("price") or 0)
        if shares <= 0:
            continue
        if action in OPENS:
            book[OPENS[action]].append([shares, price])
        elif action in CLOSES:
            side = CLOSES[action]
            _close(book[side], shares, price, side)
    return book


def build_open_lots(trades: list, side: str = "long") -> deque:
    return build_book(trades)[side]


def fifo_realized(open_lots: deque, shares: float, price: float, side: str = "long") -> float:
    """P&L from closing this many shares at this price. Doesn't change open_lots."""
    return round(_close(deque(list(l) for l in open_lots), shares, price, side)[0], 2)


def blended_cost(open_lots: deque) -> tuple[float, float]:
    """Total shares and average price of the open lots"""
    total = sum(l[0] for l in open_lots)
    if total <= 0:
        return 0.0, 0.0
    return round(total, 4), round(sum(l[0] * l[1] for l in open_lots) / total, 4)


def fifo_preview(prior_trades: list, shares: float, price: float, action: str = "Sell", on=None) -> dict:
    """P&L for closing a position, given the other trades.

    With a date, trades after it are ignored, so a sell can't use shares bought later.
    """
    side = CLOSES.get(str(action).lower(), "long")
    if on:
        prior_trades = [t for t in prior_trades if str(t.get("date") or "") <= str(on)]
    lots = build_open_lots(prior_trades, side)
    open_shares, cost = blended_cost(lots)
    return {
        "realized_pnl": fifo_realized(lots, shares, price, side),
        "open_shares": open_shares, "blended_cost": cost, "side": side,
        "sufficient_lots": open_shares + 1e-4 >= float(shares),
    }
