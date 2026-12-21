"""FIFO P&L for the trade journal.

A trade is {action, shares, price, date}. Shorts are negative lots.
"""
from __future__ import annotations

from collections import deque


def _ordered(trades: list) -> list:
    return sorted(trades, key=lambda t: (str(t.get("date") or ""), t.get("id", 0)))


def build_open_lots(trades: list) -> deque:
    """Goes through the trades in order and returns the open lots as [shares, price].

    Sells use up the oldest lots first.
    """
    lots: deque = deque()
    for t in _ordered(trades):
        action = str(t.get("action", "")).lower()
        shares = float(t.get("shares") or 0)
        price = float(t.get("price") or 0)
        if shares <= 0:
            continue
        if action in ("buy", "cover"):
            lots.append([shares, price])
        elif action in ("sell", "short"):
            remaining = shares
            while remaining > 1e-9 and lots:
                lot = lots[0]
                take = min(lot[0], remaining)
                lot[0] -= take
                remaining -= take
                if lot[0] <= 1e-9:
                    lots.popleft()
            # sold more than we had, ignore the rest
    return lots


def fifo_realized(open_lots: deque, sell_shares: float, sell_price: float) -> float:
    """P&L from selling sell_shares at sell_price"""
    remaining = float(sell_shares)
    pnl = 0.0
    lots = deque([list(l) for l in open_lots])   # copy
    while remaining > 1e-9 and lots:
        lot = lots[0]
        take = min(lot[0], remaining)
        pnl += take * (sell_price - lot[1])
        lot[0] -= take
        remaining -= take
        if lot[0] <= 1e-9:
            lots.popleft()
    return round(pnl, 2)


def blended_cost(open_lots: deque) -> tuple[float, float]:
    """Total shares and average cost of the open lots"""
    total = sum(l[0] for l in open_lots)
    if total <= 0:
        return 0.0, 0.0
    cost = sum(l[0] * l[1] for l in open_lots) / total
    return round(total, 4), round(cost, 4)


def fifo_preview(prior_trades: list, sell_shares: float, sell_price: float) -> dict:
    """P&L and cost basis for a new sell, given the earlier trades"""
    lots = build_open_lots(prior_trades)
    shares, cost = blended_cost(lots)
    realized = fifo_realized(lots, sell_shares, sell_price)
    return {
        "realized_pnl": realized,
        "open_shares": shares,
        "blended_cost": cost,
        "sufficient_lots": shares + 1e-9 >= float(sell_shares),
    }
