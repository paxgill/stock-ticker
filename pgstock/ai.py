"""AI summaries using the Claude API. Optional.

ANTHROPIC_MODEL picks the model. The default is the cheapest current one, which is
plenty for explaining numbers the app already worked out.

With no ANTHROPIC_API_KEY, or if a call fails, these return None and the app
uses the rule-based text instead. Nothing here should crash a request.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re

import requests

from .signals import DISCLAIMER

log = logging.getLogger(__name__)
DEFAULT_MODEL = "claude-haiku-5-5"
MODEL = os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
_API_URL = "https://api.anthropic.com/v1/messages"
_API_VERSION = "2023-06-01"
_TIMEOUT = 40
_THINKING_ROOM = 1500         # thinking counts toward max_tokens, so leave space for it
_AI_SYMBOL = "__ai__"          # symbol used for AI rows in the cache table

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# Cache functions, create_app sets these
# get_fn(symbol, endpoint, ttl_hours) -> data or None
# set_fn(symbol, endpoint, data)
_cache_get = None
_cache_set = None


def set_cache_backend(get_fn, set_fn):
    global _cache_get, _cache_set
    _cache_get, _cache_set = get_fn, set_fn


def ai_enabled() -> bool:
    return bool(ANTHROPIC_API_KEY)


def with_disclaimer(text: str) -> str:
    """Adds the disclaimer if it isn't already there"""
    if not text:
        return text
    if "not financial advice" in text.lower():
        return text
    return f"{text.rstrip()}\n\n{DISCLAIMER}"


# API call
def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z0-9]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t.strip()


def _request(system: str, user_text: str, max_tokens: int, feature: str) -> str | None:
    headers = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": _API_VERSION,
        "content-type": "application/json",
    }
    body = {
        "model": MODEL,
        "max_tokens": max_tokens + _THINKING_ROOM,
        "system": system,
        "messages": [{"role": "user", "content": user_text}],
        "output_config": {"effort": "low"},
    }
    try:
        resp = requests.post(_API_URL, headers=headers, json=body, timeout=_TIMEOUT)
        if resp.status_code == 400 and "output_config" in body:
            del body["output_config"]              # older models don't have it
            resp = requests.post(_API_URL, headers=headers, json=body, timeout=_TIMEOUT)
        if resp.status_code != 200:
            log.warning("AI %s: HTTP %s, using the normal text", feature, resp.status_code)
            return None
        data = resp.json()
        usage = data.get("usage") or {}
        log.info("AI %s: model=%s in=%s out=%s tokens", feature, MODEL,
                 usage.get("input_tokens"), usage.get("output_tokens"))
        if data.get("stop_reason") in ("refusal", "max_tokens"):
            log.warning("AI %s: stopped early (%s)", feature, data["stop_reason"])
            return None
        text = "".join(p.get("text", "") for p in data.get("content") or [] if p.get("type") == "text")
        return text.strip() or None
    except (requests.RequestException, ValueError, AttributeError, TypeError) as e:
        log.warning("AI %s failed: %s", feature, type(e).__name__)
        return None


def _digest(text: str) -> str:
    """Short and the same in every process, unlike hash()"""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def ask(system: str, user_text: str, max_tokens: int = 512,
        cache_key: str | None = None, ttl_hours: float = 1.0,
        feature: str = "ask", force: bool = False) -> str | None:
    """Returns the model's text, or None if it failed or AI is off.

    Uses the cache when cache_key is set, force skips it.
    """
    if not ai_enabled():
        return None
    ep = (cache_key or "")[:50]
    if cache_key and not force and _cache_get:
        try:
            cached = _cache_get(_AI_SYMBOL, ep, ttl_hours)
            if isinstance(cached, dict) and "text" in cached:
                return cached["text"]
        except Exception:
            pass
    text = _request(system, user_text, max_tokens, feature)
    if text is None:
        return None
    if cache_key and _cache_set:
        try:
            _cache_set(_AI_SYMBOL, ep, {"text": text})
        except Exception:
            pass
    return text


def _json_call(system: str, user_text: str, max_tokens: int, feature: str,
               cache_key=None, ttl_hours=1.0, force=False):
    sys_json = system + ("\n\nRespond with ONLY valid JSON — no prose, no "
                         "markdown, no code fences.")
    raw = ask(sys_json, user_text, max_tokens, cache_key, ttl_hours, feature, force)
    if raw is None:
        return None
    try:
        return json.loads(_strip_fences(raw))
    except Exception:
        log.warning("AI %s: the answer wasn't JSON", feature)
        return None


# Morning briefing
def morning_briefing(payload: dict, force: bool = False) -> str | None:
    system = (
        "You are a markets desk assistant writing a brief morning note for one "
        "retail investor's personal watchlist. Use ONLY the data provided in the "
        "user message. Do not invent numbers, news, or outside facts. Plain prose, "
        "at most 120 words, no headers or bullet lists. State what changed and what "
        "is worth watching today. No price predictions, no buy/sell advice."
    )
    user = json.dumps(payload, separators=(",", ":"))
    text = ask(system, user, max_tokens=300, cache_key=f"briefing:{_digest(user)}",
                      ttl_hours=0.5, feature="briefing", force=force)
    return with_disclaimer(text) if text else None


# Signal explanation
def explain_signal(analysis: dict, force: bool = False) -> str | None:
    symbol = analysis.get("symbol", "?")
    signal = analysis.get("signal", "HOLD")
    bucket = int(round((analysis.get("confidence", 50)) / 10.0) * 10)
    cache_key = f"sig:{symbol}:{signal}:{bucket}"
    system = (
        "You explain a transparent rule-based trading signal to a beginner. Use "
        "ONLY the computation in the user message (signals, families, regime, "
        "confidence, suggested stop). Do NOT introduce any outside claim about the "
        "company, its products, news, or fundamentals. No price predictions. In 3-4 "
        "sentences, explain plainly why the engine reached this signal and name the "
        "single strongest counter-signal pulling the other way. In a long test these scores had "
        "no measurable edge, so never suggest that a score makes a move more likely."
    )
    user = json.dumps({
        "symbol": symbol, "signal": signal, "confidence": analysis.get("confidence"),
        "weighted_score": analysis.get("weighted_score"),
        "regime": analysis.get("regime", {}).get("label"),
        "families": analysis.get("families"),
        "signals": [{"name": s.get("name"), "direction": s.get("direction"),
                     "score": s.get("score"), "reason": s.get("reason")}
                    for s in analysis.get("signals", [])],
        "confirmations": analysis.get("confirmations"),
        "suggested_stop": analysis.get("suggested_stop"),
    }, separators=(",", ":"))
    text = ask(system, user, max_tokens=260, cache_key=cache_key,
                      ttl_hours=4, feature="signal_explain", force=force)
    return with_disclaimer(text) if text else None


# Journal review
def journal_review(trades: list, force: bool = False) -> dict | None:
    system = (
        "You are reviewing one trader's own trade log to surface patterns for "
        "self-reflection. Use ONLY the trades provided. Return 4-6 short "
        "observations, each phrased as a question to consider (not an instruction "
        "or recommendation). Look at: win rate when a signal was followed vs not, "
        "hold-time tendencies, and concentration. No predictions, no advice. "
        'Return JSON: {"observations": ["...", "..."]}.'
    )
    user = json.dumps({"trades": trades}, separators=(",", ":"))
    data = _json_call(system, user, max_tokens=500, feature="journal_review",
                      cache_key=None, force=force)
    if not data or "observations" not in data:
        return None
    obs = [str(o) for o in data["observations"]][:6]
    return {"observations": obs, "disclaimer": DISCLAIMER}


# Watchlist questions
def watchlist_query(query: str, candidates: list) -> dict | None:
    system = (
        "You filter a provided list of stocks to match a user's natural-language "
        "question. Use ONLY the per-stock data given (signal, confidence, regime, "
        "RSI, momentum, etc.). You have NO outside knowledge of these tickers; never "
        "use any. Select the symbols that match and give a one-line reason for each "
        'drawn only from the provided fields. Return JSON: '
        '{"matches":[{"symbol":"X","reason":"..."}]}. If none match, return an empty list.'
    )
    user = json.dumps({"question": query, "stocks": candidates}, separators=(",", ":"))
    data = _json_call(system, user, max_tokens=600, feature="watchlist_query")
    if not data or "matches" not in data:
        return None
    valid = {c.get("symbol") for c in candidates}
    matches = [m for m in data["matches"]
               if isinstance(m, dict) and m.get("symbol") in valid]
    return {"matches": matches, "disclaimer": DISCLAIMER}


# Scoreboard explanation
def scoreboard_postmortem(stats: dict, force: bool = False) -> str | None:
    system = (
        "You interpret a signal-accuracy scoreboard for one trader's watchlist. Use "
        "ONLY the numbers provided (cross-sectional rank IC by horizon, hit rates, "
        "BUY/SELL/HOLD forward-return table, by-regime breakdown, sample sizes). Lead "
        "with whether the signals show real predictive power or look like noise, citing "
        "the IC, its interval and n_effective. If the verdict is not_distinguishable or too_few, say plainly "
        "that this can't be told apart from luck. Name the strongest and weakest regime or signal type. Close "
        "with one caveat about sample size, survivorship, or overfitting. 4-6 sentences. "
        "No outside claims, no predictions."
    )
    user = json.dumps(stats, separators=(",", ":"))
    key = f"sbpm:{_digest(user)}"
    text = ask(system, user, max_tokens=320, cache_key=key, ttl_hours=6,
                      feature="scoreboard_postmortem", force=force)
    return with_disclaimer(text) if text else None


def timemachine_explain(payload: dict, symbol: str, as_of: str, force: bool = False) -> str | None:
    system = (
        "You explain a single reconstructed trading signal and its realized outcome. "
        "Use ONLY the provided computation (the indicator panel, regime, confidence, "
        "suggested stop) and the realized forward returns. No outside knowledge of the "
        "company, no predictions. Explicitly note this is one example, not evidence of "
        "whether the signal works. 3-4 sentences."
    )
    user = json.dumps(payload, separators=(",", ":"))
    key = f"tmx:{symbol}:{as_of}:{_digest(user)}"
    text = ask(system, user, max_tokens=240, cache_key=key, ttl_hours=4,
                      feature="timemachine_explain", force=force)
    return with_disclaimer(text) if text else None


# Backtest explanation
def backtest_postmortem(stats: dict, trades: list, force: bool = False) -> str | None:
    system = (
        "You explain the results of a hypothetical strategy backtest. Use ONLY the "
        "stats and trades provided. In 3-4 sentences, describe where the strategy "
        "made or lost its money (winning vs losing stretches, win/loss asymmetry) "
        "and end with one caveat about overfitting or small sample size. No "
        "predictions, no advice."
    )
    user = json.dumps({"stats": stats, "trades": trades[:40]}, separators=(",", ":"))
    text = ask(system, user, max_tokens=260, feature="backtest_postmortem", force=force)
    return with_disclaimer(text) if text else None
