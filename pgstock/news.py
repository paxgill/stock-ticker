"""Headlines from Finnhub, only with a key"""
import logging
import re
import time
from datetime import timedelta

import requests
from flask import current_app

from .database import cache_get, cache_set
from .market import today_et

log = logging.getLogger(__name__)

# Words for news sentiment
_BULL = {'beat','beats','growth','surge','surges','rally','rallies','record',
         'profit','profits','rise','rises','strong','buy','upgrade','upgraded',
         'bullish','gain','gains','positive','exceeds','raises','outperform',
         'boost','boosted','higher','soar','soars','lifts','top'}
_BEAR = {'miss','misses','loss','losses','drop','drops','fall','falls','decline',
         'declines','down','sell','downgrade','downgraded','bearish','cut','cuts',
         'reduce','concern','concerns','risk','warning','disappoints','below',
         'weak','weakness','layoff','layoffs','slump','slumps','disappointing'}


def news_sentiment(text: str) -> str:
    """bull, bear or neutral, from counting words. A rough guess."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    bull, bear = len(words & _BULL), len(words & _BEAR)
    return "bull" if bull > bear else "bear" if bear > bull else "neutral"


def _ago(ts: int) -> str:
    if not ts:
        return ""
    s = max(0, time.time() - ts)
    if s < 3600:
        return f"{max(1, int(s // 60))}m ago"
    return f"{int(s // 3600)}h ago" if s < 86400 else f"{int(s // 86400)}d ago"


def ticker_news(symbol: str) -> dict:
    key = current_app.config["FINNHUB_API_KEY"]
    if not key:
        return {"no_key": True, "articles": []}
    articles = cache_get(symbol, "finnhub_news", ttl_hours=4)
    if articles is None:
        day = today_et()
        try:
            r = requests.get("https://finnhub.io/api/v1/company-news", timeout=8, headers={"X-Finnhub-Token": key},
                             params={"symbol": symbol, "from": (day - timedelta(days=7)).isoformat(),
                                     "to": day.isoformat()})
            raw = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError) as e:
            log.warning("Finnhub failed: %s", type(e).__name__)
            raw = None
        if not isinstance(raw, list):
            return {"articles": [], "error": "Finnhub didn't answer. Try again in a bit."}
        articles = []
        for art in raw:
            url = str(art.get("url") or "")
            if url.startswith(("https://", "http://")) and len(articles) < 5:
                headline = str(art.get("headline") or "")
                articles.append({"headline": headline, "source": str(art.get("source") or ""), "url": url,
                                 "ts": int(art.get("datetime") or 0), "sentiment": news_sentiment(headline)})
        cache_set(symbol, "finnhub_news", articles)
    if isinstance(articles, dict):
        articles = articles.get("articles", [])
    return {"articles": [{**a, "time_ago": _ago(a["ts"]) if a.get("ts") else a.get("time_ago", "")} for a in articles]}
