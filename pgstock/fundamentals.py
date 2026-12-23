"""Company fundamentals and filings.

SEC EDGAR is the first choice because it's the original source and needs no key, only a
contact in SEC_USER_AGENT. FMP is next if there's a key, then Yahoo.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from datetime import date

import requests
from flask import current_app

from . import market
from .database import cache_get, cache_set

log = logging.getLogger(__name__)
FMP_BASE = "https://financialmodelingprep.com/stable"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_DATA = "https://data.sec.gov"
PERIODS = 12              # quarters to keep
TOO_OLD = 230             # days since the last quarter ended, after which another source gets a try


# FMP. The free plan covers few symbols, so a miss is normal.
def _fmp(endpoint: str, symbol: str, **params):
    cache_key = f"fmp:{endpoint}"
    cached = cache_get(symbol, cache_key)
    if cached is not None:
        return cached or None
    try:
        r = requests.get(f"{FMP_BASE}/{endpoint}", params={"symbol": symbol, **params}, timeout=8,
                         headers={"apikey": current_app.config["FMP_API_KEY"]})
        if r.status_code in (402, 403, 404):
            cache_set(symbol, cache_key, [])         # not on this plan, don't use up calls asking again
            return None
        data = r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError) as e:
        log.warning("FMP %s failed: %s", endpoint, type(e).__name__)
        return None
    if not isinstance(data, list):
        return None
    cache_set(symbol, cache_key, data)
    return data or None


def _growth(new, old):
    return (new - old) / abs(old) if new is not None and old else None


def _num(x):
    try:
        f = float(x)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def fmp_summary(symbol: str) -> dict | None:
    """Growth and margins from FMP, or None if it had nothing. Growth is against the same
    quarter a year earlier, so it needs 5 quarters.
    """
    income = _fmp("income-statement", symbol, period="quarter", limit=5)
    cash = _fmp("cash-flow-statement", symbol, period="quarter", limit=5)
    ratios = _fmp("ratios-ttm", symbol)
    if not (income or cash or ratios):
        return None
    out = {"revenue_growth": None, "earnings_growth": None, "profit_margins": None,
           "revenue_3q_growth": None, "earnings_3q_growth": None, "fcf_positive": None}
    if income:
        revs = [_num(q.get("revenue")) for q in income]
        nets = [_num(q.get("netIncome")) for q in income]
        for key, v in (("revenue_3q_growth", revs), ("earnings_3q_growth", nets)):
            if len(v) >= 3 and None not in v[:3]:
                out[key] = v[0] > v[1] > v[2]
        if len(income) >= 5:
            out["revenue_growth"], out["earnings_growth"] = _growth(revs[0], revs[4]), _growth(nets[0], nets[4])
    if cash:
        fcf = _num(cash[0].get("freeCashFlow"))
        out["fcf_positive"] = fcf > 0 if fcf is not None else None
    if ratios:
        out["profit_margins"] = _num(ratios[0].get("netProfitMarginTTM"))
        out["trailing_pe"] = _num(ratios[0].get("priceToEarningsRatioTTM") or ratios[0].get("peRatioTTM"))
    return out


def dividend_yield(info: dict):
    """As a fraction, 0.0044 for 0.44%. Yahoo's own dividendYield field has been both a
    fraction and a percent, so work it out from the dividend when possible.
    """
    rate, price = _num(info.get("dividendRate")), _num(info.get("regularMarketPrice") or info.get("currentPrice"))
    if rate is not None and price:
        return round(rate / price, 5)
    return _num(info.get("trailingAnnualDividendYield"))


def chart_fundamentals(symbol: str) -> dict:
    """The fundamentals panel under the chart. data_source says who actually answered."""
    info = market.info(symbol)
    out = {
        "long_name": info.get("longName"), "currency": info.get("currency") or "USD", "sector": info.get("sector"), "market_cap": _num(info.get("marketCap")),
        "beta": _num(info.get("beta")), "52w_high": _num(info.get("fiftyTwoWeekHigh")),
        "52w_low": _num(info.get("fiftyTwoWeekLow")), "dividend_yield": dividend_yield(info),
        "forward_pe": _num(info.get("forwardPE")), "trailing_pe": _num(info.get("trailingPE")),
        "revenue_growth": _num(info.get("revenueGrowth")), "earnings_growth": _num(info.get("earningsGrowth")),
        "profit_margins": _num(info.get("profitMargins")), "revenue_3q_growth": None,
        "earnings_3q_growth": None, "fcf_positive": None, "data_source": "yfinance" if info else None,
    }
    if current_app.config["FMP_API_KEY"]:
        fmp = fmp_summary(symbol)
        if fmp:
            out.update({k: v for k, v in fmp.items() if v is not None and not (k == "trailing_pe" and out[k])})
            out["data_source"] = "fmp"
    return out


# SEC EDGAR
_sec_lock = threading.Lock()
_sec_last = 0.0


def _sec_get(url: str):
    """One SEC request, or None. They allow 10 a second."""
    global _sec_last
    with _sec_lock:
        time.sleep(max(0.0, _sec_last + 0.12 - time.monotonic()))
        _sec_last = time.monotonic()
    try:
        r = requests.get(url, headers={"User-Agent": current_app.config["SEC_USER_AGENT"]}, timeout=15)
        if r.status_code == 200:
            return r.json()
        log.warning("SEC said %s for %s", r.status_code, url)
    except (requests.RequestException, ValueError) as e:
        log.warning("SEC request failed: %s", type(e).__name__)
    return None


def _cik(symbol: str):
    """The SEC's company number as 10 digits. None if we couldn't look, "" if it isn't listed."""
    table = cache_get("__sec__", "tickers", 24 * 7)
    if table is None:
        raw = _sec_get(SEC_TICKERS)
        if not raw:
            return None
        table = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in raw.values()}
        cache_set("__sec__", "tickers", table)
    cik = table.get(symbol) or table.get(symbol.replace(".", "-"))
    return f"{cik:010d}" if cik else ""


# Banks report revenue after interest costs. For everyone else, sales to customers can be only part of
# the total (Berkshire's insurance, Circle's interest), so the biggest of these is the total.
BANK_REVENUE = ("RevenuesNetOfInterestExpense",)
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")
OTHER_REVENUE = ("RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesExcludingInterestAndDividends")
# The first is what belongs to shareholders. ProfitLoss also has the part that belongs to others.
NET_INCOME = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")
OPERATING_CASH = ("NetCashProvidedByUsedInOperatingActivities",
                  "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")
GROSS_PROFIT, OPERATING_INCOME = ("GrossProfit",), ("OperatingIncomeLoss",)


def _facts(gaap: dict, tag: str) -> dict:
    """{(start, end): value}. Companies refile old numbers, so the newest filing wins."""
    best = {}
    for row in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
        if not (row.get("start") and row.get("end")) or _num(row.get("val")) is None:
            continue
        # Proxy statements repeat the year's profit for the pay table, by another definition or in thousands
        if "14A" in str(row.get("form")) or "14C" in str(row.get("form")):
            continue
        key = (row["start"], row["end"])
        if key not in best or str(row.get("filed")) >= best[key][0]:
            best[key] = (str(row.get("filed")), float(row["val"]))
    return {key: value for key, (_, value) in best.items()}


def _first(gaap: dict, tags) -> dict:
    """Quarters from the first tag that has them, filling gaps from the others. Each tag is split into
    quarters on its own, so a year from one is never compared with quarters from another.
    """
    out = {}
    for tag in tags:
        for end, value in quarterly(_facts(gaap, tag)).items():
            out.setdefault(end, value)
    return out


def sec_quarters(gaap: dict) -> dict:
    """{name: {quarter end: value}} for every number we show"""
    revenue = _first(gaap, BANK_REVENUE)
    totals: dict = {}
    for tag in REVENUE:
        for end, value in quarterly(_facts(gaap, tag)).items():
            totals[end] = max(value, totals.get(end, value))
    for more in (totals, _first(gaap, OTHER_REVENUE)):
        for end, value in more.items():
            revenue.setdefault(end, value)
    return {"revenue": dict(sorted(revenue.items())), "net": _first(gaap, NET_INCOME), "cash": _first(gaap, OPERATING_CASH),
            "capex": _first(gaap, CAPEX), "gross": _first(gaap, GROSS_PROFIT), "operating": _first(gaap, OPERATING_INCOME)}


def quarterly(facts: dict) -> dict:
    """{quarter end: value for that quarter alone}.

    Filings give year-to-date totals for cash flow and full years for Q4, so those are
    worked out by subtracting the part of the year already known.
    """
    days = lambda k: (date.fromisoformat(k[1]) - date.fromisoformat(k[0])).days
    out = {k[1]: v for k, v in facts.items() if 80 <= days(k) <= 100}
    by_start: dict = {}
    for (start, end), v in facts.items():
        if 80 <= days((start, end)) <= 380:
            by_start.setdefault(start, []).append((end, v))
    for start, rows in by_start.items():
        rows.sort()
        for (end0, v0), (end1, v1) in zip(rows, rows[1:]):
            if 80 <= days((end0, end1)) <= 100:
                out.setdefault(end1, v1 - v0)
        # A full year with only separate quarters filed: Q4 is the year minus the other three
        end, year = rows[-1]
        if days((start, end)) >= 350 and end not in out:
            inside = [v for e, v in out.items() if start < e < end]
            if len(inside) == 3:
                out[end] = year - sum(inside)
    return dict(sorted(out.items()))


def series(values: dict) -> list:
    """Oldest first, with growth against the same quarter a year before, in percent"""
    ends = sorted(values)
    out = []
    for e in ends:
        d = date.fromisoformat(e)
        before = [v for x, v in values.items() if 350 <= (d - date.fromisoformat(x)).days <= 380]
        yoy = _growth(values[e], before[0]) if before else None
        out.append({"period": f"{d:%b %Y}", "end": e, "value": values[e],
                    "yoy": round(yoy * 100, 1) if yoy is not None else None})
    return out[-PERIODS:]


def _margins(revenue: dict, parts: dict) -> dict:
    """Percent of revenue over the last four quarters, or None without all four"""
    ends = sorted(revenue)[-4:]
    total = sum(revenue[e] for e in ends)
    return {name: round(sum(v[e] for e in ends) / total * 100, 1)
            if len(ends) == 4 and total > 0 and all(e in v for e in ends) else None for name, v in parts.items()}


def _package(source, revenue, net, fcf, gross, operating, currency="USD") -> dict:
    revenue = {e: v for e, v in revenue.items() if v >= 0}         # Yahoo sometimes has impossible sales
    ends = sorted(set(revenue) | set(net))
    return {"source": source, "currency": currency, "as_of": ends[-1] if ends else None, "revenue": series(revenue),
            "net_income": series(net), "fcf": series(fcf),
            "margins": _margins(revenue, {"gross": gross, "operating": operating, "net": net, "fcf": fcf}),
            "reason": None}


def _from_sec(symbol):
    if not current_app.config["SEC_USER_AGENT"]:
        return None
    cik = _cik(symbol)
    raw = _sec_get(f"{SEC_DATA}/api/xbrl/companyfacts/CIK{cik}.json") if cik else None
    gaap = ((raw or {}).get("facts") or {}).get("us-gaap") or {}
    q = sec_quarters(gaap)
    if not q["revenue"] and not q["net"]:
        return None
    fcf = {e: v - q["capex"][e] for e, v in q["cash"].items() if e in q["capex"]}
    return _package("sec", q["revenue"], q["net"], fcf, q["gross"], q["operating"])


def _from_fmp(symbol):
    if not current_app.config["FMP_API_KEY"]:
        return None
    income = _fmp("income-statement", symbol, period="quarter", limit=5)
    cash = _fmp("cash-flow-statement", symbol, period="quarter", limit=5) or []
    if not income:
        return None
    pick = lambda rows, f: {str(r["date"])[:10]: _num(r.get(f)) for r in rows
                            if r.get("date") and _num(r.get(f)) is not None}
    return _package("fmp", pick(income, "revenue"), pick(income, "netIncome"), pick(cash, "freeCashFlow"),
                    pick(income, "grossProfit"), pick(income, "operatingIncome"))


def _from_yahoo(symbol):
    tables = market.statements(symbol)
    if not tables:
        return None

    def pick(table, *names):
        for n in names:
            if table is not None and n in table.index:
                return {c.date().isoformat(): float(v) for c, v in table.loc[n].items() if _num(v) is not None}
        return {}
    income, cash = tables["income"], tables["cash"]
    out = _package("yfinance", pick(income, "Total Revenue", "Operating Revenue"), pick(income, "Net Income"),
                   pick(cash, "Free Cash Flow"), pick(income, "Gross Profit"), pick(income, "Operating Income"),
                   market.info(symbol).get("financialCurrency") or "USD")
    return out if out["revenue"] or out["net_income"] else None


def fundamentals(symbol: str) -> dict:
    cached = cache_get(symbol, "fundamentals2", 24)          # the 2 leaves behind numbers saved before a fix
    if cached:
        return cached
    old = None
    for load in (_from_sec, _from_fmp, _from_yahoo):
        out = load(symbol)
        # Foreign companies can stop filing quarters with the SEC, so its newest one may be years old
        if out and (market.today_et() - date.fromisoformat(out["as_of"])).days > TOO_OLD:
            old, out = old or out, None
        if out:
            cache_set(symbol, "fundamentals2", out)
            return out
    if old:
        return old
    state = market.provider.snapshot()
    reason = market.provider.trouble() if state["provider"] != "ok" else (
        "No quarterly statements found. Funds and many foreign companies don't have them.")
    return {"source": None, "as_of": None, "revenue": [], "net_income": [], "fcf": [], "margins": {}, "reason": reason}


FORMS = {"10-K": "Annual report", "10-Q": "Quarterly report", "8-K": "News the company has to report",
         "DEF 14A": "Proxy statement", "S-1": "Registration for new shares", "20-F": "Annual report (foreign company)",
         "6-K": "Report (foreign company)", "SC 13D": "Someone bought a big stake", "SC 13G": "Someone holds a big stake",
         "SCHEDULE 13D": "Someone bought a big stake", "SCHEDULE 13G": "Someone holds a big stake"}


def filings(symbol: str) -> dict:
    if not current_app.config["SEC_USER_AGENT"]:
        return {"enabled": False, "filings": [], "reason": (
            "Set SEC_USER_AGENT to your name and email to see filings. The SEC asks every app for a contact. No key needed.")}
    cached = cache_get(symbol, "filings", 6)
    if cached is not None:
        return {"enabled": True, "reason": None if cached else "No recent filings.", "filings": cached}
    cik = _cik(symbol)
    if cik == "":
        return {"enabled": True, "reason": "The SEC doesn't list this ticker.", "filings": []}
    raw = _sec_get(f"{SEC_DATA}/submissions/CIK{cik}.json") if cik else None
    if raw is None:
        return {"enabled": True, "reason": "The SEC didn't answer. Try again in a bit.", "filings": []}
    recent = (raw.get("filings") or {}).get("recent") or {}
    out = []
    for form, filed, number, doc in zip(*(recent.get(k) or [] for k in
                                          ("form", "filingDate", "accessionNumber", "primaryDocument"))):
        base = form.removesuffix("/A")
        if base in FORMS and len(out) < 15:
            out.append({"form": form, "filed": filed, "title": FORMS[base] + (" (amended)" if form != base else ""),
                        "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{number.replace('-', '')}/{doc}"})
    cache_set(symbol, "filings", out)
    return {"enabled": True, "reason": None if out else "No recent filings.", "filings": out}
