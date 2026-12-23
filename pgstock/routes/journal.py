"""Portfolio positions, the trade journal, risk and position sizes"""
import csv
import io

from flask import Blueprint, Response, jsonify, request

from .. import market, validate
from ..models import PortfolioPosition, TradeLog, db
from ..portfolio import CLOSES, blended_cost, build_book, fifo_preview
from ..risk import portfolio_risk, position_size
from ..validate import ApiError

bp = Blueprint("journal", __name__)


FORMULA = ("=", "+", "-", "@", "\t", "\r", "\n")


def csv_response(rows, fields, filename):
    """Text that starts like a formula gets a quote in front, so Excel doesn't run it"""
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in FORMULA else v
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    writer.writerows({k: safe(v) for k, v in r.items()} for r in rows)
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


def _get(model, row_id):
    row = db.session.get(model, row_id)
    if row is None:
        raise ApiError("That entry doesn't exist anymore.", "not_found")
    return row


def _shares(v):
    return validate.number(v, "Shares", above=0, hi=1e12)


def _price(v, name="Price"):
    return validate.number(v, name, lo=0, hi=1e12)


# Positions
@bp.get("/api/portfolio")
def get_portfolio():
    return jsonify([p.to_dict() for p in PortfolioPosition.query.order_by(PortfolioPosition.created_at, PortfolioPosition.id).all()])


@bp.post("/api/portfolio")
def add_position():
    d = validate.body()
    pos = PortfolioPosition(symbol=validate.symbol(d.get("symbol"), 10), shares=_shares(d.get("shares")),
                            cost_basis=_price(d.get("cost_basis"), "Cost basis"),
                            date_acquired=validate.day(d.get("date_acquired"), "Date acquired"),
                            notes=validate.text(d.get("notes"), "Notes"))
    db.session.add(pos)
    db.session.commit()
    return jsonify(pos.to_dict()), 201


@bp.put("/api/portfolio/<int:pid>")
def update_position(pid):
    pos, d = _get(PortfolioPosition, pid), validate.body()
    if "shares" in d:
        pos.shares = _shares(d["shares"])
    if "cost_basis" in d:
        pos.cost_basis = _price(d["cost_basis"], "Cost basis")
    if "notes" in d:
        pos.notes = validate.text(d["notes"], "Notes")
    if d.get("date_acquired"):
        pos.date_acquired = validate.day(d["date_acquired"], "Date acquired")
    db.session.commit()
    return jsonify(pos.to_dict())


@bp.delete("/api/portfolio/<int:pid>")
def delete_position(pid):
    db.session.delete(_get(PortfolioPosition, pid))
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/portfolio/summary")
def portfolio_summary():
    """Portfolio totals from the quotes sent by the page. A ticker without one counts at cost."""
    quotes = validate.body().get("quotes") or {}
    if not isinstance(quotes, dict):
        raise ApiError("Quotes have to be sent as an object.")
    positions = PortfolioPosition.query.all()
    value = invested = day_gain = 0.0
    ranked, unpriced, converted, unconverted = [], [], [], []
    for pos in positions:
        q = quotes.get(pos.symbol)
        q = q if isinstance(q, dict) else {}
        price = q.get("price")
        if not isinstance(price, (int, float)) or isinstance(price, bool):
            price = pos.cost_basis
            unpriced.append(pos.symbol)
        change = q.get("change")
        # Both sides use today's rate. What the exchange rate did since you bought isn't known here.
        rate = q.get("usd_rate")
        if q.get("currency") not in (None, "USD"):
            if not isinstance(rate, (int, float)) or isinstance(rate, bool):
                rate = 1
                unconverted.append(pos.symbol)
            else:
                converted.append(pos.symbol)
        else:
            rate = 1
        now, cost = pos.shares * price * rate, pos.shares * pos.cost_basis * rate
        value += now
        invested += cost
        day_gain += pos.shares * rate * (change if isinstance(change, (int, float)) else 0)
        ranked.append({"symbol": pos.symbol, "pnl_pct": (now - cost) / cost * 100 if cost else 0})
    ranked.sort(key=lambda r: -r["pnl_pct"])
    return jsonify({
        "total_value": round(value, 2), "total_invested": round(invested, 2), "total_pnl": round(value - invested, 2),
        "total_pnl_pct": round((value - invested) / invested * 100, 2) if invested else 0, "day_gain": round(day_gain, 2),
        "best_performer": ranked[0] if ranked else None,
        # With one position the worst is the same as the best, so leave it out
        "worst_performer": ranked[-1] if len(ranked) >= 2 else None,
        "unpriced": sorted(set(unpriced)), "converted": sorted(set(converted)),
        "unconverted": sorted(set(unconverted)),
    })


@bp.post("/api/portfolio/import")
def import_portfolio():
    """Adds positions from CSV rows: symbol,shares,cost_basis[,date[,notes]]. Reads its own export too."""
    text = validate.text(validate.body().get("text"), "Text", 500_000)
    results = []
    for parts in csv.reader(io.StringIO(text)):
        # Our own export puts a quote in front of text that looks like a formula
        parts = [p[1:] if p[:1] == "'" and p[1:2] in FORMULA else p for p in (p.strip() for p in parts)]
        row = ",".join(parts)[:80]
        if not any(parts) or parts[0].lower().startswith("symbol"):
            continue
        if len(parts) < 3:
            results.append({"row": row, "status": "bad format"})
            continue
        try:
            float(parts[1]), float(parts[2])
        except ValueError:
            results.append({"row": row, "status": "non-numeric shares/cost"})
            continue
        try:
            pos = PortfolioPosition(symbol=validate.symbol(parts[0], 10), shares=_shares(parts[1]),
                                    cost_basis=_price(parts[2], "Cost basis"),
                                    date_acquired=validate.day(parts[3] if len(parts) > 3 else None),
                                    notes=validate.text(parts[4] if len(parts) > 4 else "", "Notes"))
        except ApiError as e:
            results.append({"row": row, "status": e.message})
            continue
        db.session.add(pos)
        results.append({"symbol": pos.symbol, "status": "added", "shares": pos.shares, "cost_basis": pos.cost_basis})
    db.session.commit()
    return jsonify({"results": results, "added": sum(r["status"] == "added" for r in results)})


@bp.get("/api/portfolio/export/csv")
def export_portfolio():
    rows = PortfolioPosition.query.order_by(PortfolioPosition.symbol).all()
    if not rows:
        return Response("No positions", mimetype="text/plain")
    return csv_response([{"Symbol": p.symbol, "Shares": p.shares, "CostBasis": p.cost_basis,
                          "DateAcquired": p.date_acquired.isoformat() if p.date_acquired else "", "Notes": p.notes or ""}
                         for p in rows], ["Symbol", "Shares", "CostBasis", "DateAcquired", "Notes"], "portfolio.csv")


# Risk
@bp.get("/api/portfolio/risk")
def risk():
    held = {}
    for p in PortfolioPosition.query.all():
        held[p.symbol] = held.get(p.symbol, 0) + p.shares
    bars = market.daily_many([*held, "SPY"], "2y", max_age=1800) if held else {}
    info = market.info_many([s for s in held if s in bars], max_age=24 * 3600, wait=12)
    prices = {s: r.value for s, r in bars.items()}
    money = {s: (info.get(s) or {}).get("currency") or market.about(b).currency for s, b in prices.items()}
    rates = market.usd_rates(money.values())
    unknown = sorted(s for s, c in money.items() if c != "USD" and c not in rates and s in held)
    for s, c in money.items():
        if c in rates:                      # in dollars, so the exchange rate counts as risk too
            rate = rates[c].reindex(prices[s].index, method="ffill").bfill()
            prices[s] = prices[s].assign(Close=prices[s]["Close"] * rate)
    values = {s: n * float(prices[s]["Close"].iloc[-1]) if s in bars and s not in unknown else 0.0 for s, n in held.items()}
    sectors = {s: i.get("sector") or ("Fund" if i.get("quoteType") in ("ETF", "MUTUALFUND") else None) for s, i in info.items()}
    out = portfolio_risk(values, {s: b for s, b in prices.items() if s not in unknown}, prices.get("SPY"), sectors,
                         {s: market.closing_hour(b) for s, b in prices.items()})
    foreign = sorted(s for s in held if money.get(s, "USD") in rates)
    if foreign:
        out["warnings"].append(f"{', '.join(foreign)} {'is' if len(foreign) == 1 else 'are'} not priced in dollars, so "
                               "everything here uses Yahoo's daily exchange rate.")
    if unknown:
        out["warnings"].append(f"There was no exchange rate for {', '.join(unknown)}.")
    if not held:
        out["warnings"].append("Add a position to see its risk.")
    return jsonify(out)


@bp.post("/api/position-size")
def size():
    d = validate.body()
    entry, stop = (validate.number(d.get(k), k.capitalize(), above=0, hi=1e12) for k in ("entry", "stop"))
    if entry == stop:
        raise ApiError("The stop can't be the same as the entry.")
    out = position_size(entry, stop, validate.number(d.get("equity"), "Account size", above=0, hi=1e12),
                        validate.number(d.get("risk_pct"), "Risk", above=0, hi=100, default=1.0),
                        validate.number(d.get("max_position_pct"), "Max position", above=0, hi=100, default=100.0))
    return jsonify({"symbol": validate.symbol(d["symbol"]) if d.get("symbol") else None, **out})


# Trades
def _trades_of(symbol, skip=None):
    return [t.to_dict() for t in TradeLog.query.filter_by(symbol=symbol).all() if t.id != skip]


@bp.get("/api/trades")
def get_trades():
    q, args = TradeLog.query, request.args
    if args.get("symbol"):
        q = q.filter_by(symbol=args["symbol"].strip().upper())
    if args.get("action"):
        q = q.filter_by(action=validate.choice(args["action"], validate.ACTIONS, "Action"))
    if args.get("start"):
        q = q.filter(TradeLog.date >= validate.day(args["start"], "Start date"))
    if args.get("end"):
        q = q.filter(TradeLog.date <= validate.day(args["end"], "End date"))
    return jsonify([t.to_dict() for t in q.order_by(TradeLog.date.desc(), TradeLog.id.desc()).all()])


@bp.post("/api/trades")
def log_trade():
    d = validate.body()
    sym = validate.symbol(d.get("symbol"), 10)
    action = validate.choice(d.get("action"), validate.ACTIONS, "Action", "Buy")
    shares, price = _shares(d.get("shares")), _price(d.get("price"))
    day = validate.day(d.get("date")) or market.today_et()
    realized = None
    if action.lower() in CLOSES:            # opening a position never has a P&L
        realized = d.get("realized_pnl")
        realized = (validate.number(realized, "Realized P&L") if realized not in (None, "")
                    else fifo_preview(_trades_of(sym), shares, price, action, day)["realized_pnl"])
    confidence = d.get("signal_confidence")
    trade = TradeLog(symbol=sym, action=action, shares=shares, price=price, date=day,
                     notes=validate.text(d.get("notes"), "Notes"), signal_triggered=validate.flag(d.get("signal_triggered")),
                     signal_type=validate.text(d["signal_type"], "Signal type", 10) if d.get("signal_type") else None,
                     signal_confidence=validate.number(confidence, "Signal confidence", 0, 100) if confidence is not None else None,
                     realized_pnl=realized)
    db.session.add(trade)
    db.session.commit()
    return jsonify(trade.to_dict()), 201


@bp.put("/api/trades/<int:tid>")
def update_trade(tid):
    trade, d = _get(TradeLog, tid), validate.body()
    if "notes" in d:
        trade.notes = validate.text(d["notes"], "Notes")
    if "realized_pnl" in d:
        v = d["realized_pnl"]
        trade.realized_pnl = validate.number(v, "Realized P&L") if v not in (None, "") else None
    db.session.commit()
    return jsonify(trade.to_dict())


@bp.delete("/api/trades/<int:tid>")
def delete_trade(tid):
    db.session.delete(_get(TradeLog, tid))
    db.session.commit()
    return jsonify({"ok": True})


@bp.get("/api/trades/export/csv")
def export_trades():
    rows = [t.to_dict() for t in TradeLog.query.order_by(TradeLog.date.desc(), TradeLog.id.desc()).all()]
    if not rows:
        return Response("No trades", mimetype="text/plain")
    return csv_response(rows, list(rows[0]), "trade_journal.csv")


@bp.post("/api/portfolio/fifo-preview")
def preview():
    """P&L and cost basis for a sell or cover before it's logged"""
    d = validate.body()
    shares, price = validate.number(d.get("shares") or 0, "Shares", lo=0), _price(d.get("price") or 0)
    action = validate.choice(d.get("action"), ("Sell", "Cover"), "Action", "Sell")
    return jsonify(fifo_preview(_trades_of(validate.text(d.get("symbol"), "Ticker", 40).strip().upper()), shares, price, action,
                                validate.day(d.get("date"))))


@bp.get("/api/portfolio/lots")
def lots():
    """Open shares and cost basis per ticker from the trade log. Shorts are their own rows."""
    by_symbol = {}
    for t in TradeLog.query.all():
        by_symbol.setdefault(t.symbol, []).append(t.to_dict())
    out = []
    for sym, trades in sorted(by_symbol.items()):
        for side, open_lots in build_book(trades).items():
            shares, cost = blended_cost(open_lots)
            if shares > 1e-9:
                out.append({"symbol": sym, "side": side, "open_shares": shares, "blended_cost": cost,
                            "lots": [{"shares": round(s, 4), "price": round(p, 4)} for s, p in open_lots]})
    return jsonify(out)

