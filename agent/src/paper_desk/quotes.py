"""Public market quotes for the paper desk. Standard-library JSON only."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

_UA = "Vibe-Trading-PaperDesk/0.1 (local paper monitor)"
_TIMEOUT = 8


def _get_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8"))


def _now() -> str:
    return datetime.now(UTC).isoformat()


def fetch_usd_hkd() -> dict[str, Any]:
    """Return USD to HKD. Falls back to a labeled 7.80 rate if the public quote fails."""
    try:
        payload = _get_json(
            "https://query1.finance.yahoo.com/v8/finance/chart/USDHKD=X?interval=1m&range=1d"
        )
        meta = payload["chart"]["result"][0]["meta"]
        rate = float(meta.get("regularMarketPrice") or meta.get("previousClose"))
        if rate <= 0:
            raise ValueError("non-positive FX rate")
        return {
            "pair": "USD/HKD",
            "rate": rate,
            "source": "Yahoo Finance public chart",
            "live": True,
            "as_of": _now(),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("USD/HKD quote unavailable: %s", exc)
        return {
            "pair": "USD/HKD",
            "rate": 7.80,
            "source": "Fallback rate 7.80, not a live quote",
            "live": False,
            "as_of": _now(),
            "error": "Public USD/HKD quote unavailable",
        }


def fetch_yahoo_last(symbol: str) -> dict[str, Any]:
    """Return the last public Yahoo price for a stock or FX symbol."""
    encoded = urllib.parse.quote(symbol, safe=".=^-")
    payload = _get_json(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1m&range=1d"
    )
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    price = meta.get("regularMarketPrice")
    previous = meta.get("chartPreviousClose") or meta.get("previousClose")
    currency = meta.get("currency") or "USD"
    if price is None:
        closes = (result.get("indicators") or {}).get("quote", [{}])[0].get("close") or []
        price = next((value for value in reversed(closes) if value is not None), None)
    if price is None:
        raise ValueError(f"no public price for {symbol}")
    return {
        "symbol": symbol,
        "price": float(price),
        "previous": float(previous) if previous is not None else None,
        "currency": currency,
        "source": "Yahoo Finance public chart",
        "as_of": _now(),
        "live": True,
    }


def fetch_okx_last(inst_id: str = "BTC-USDT") -> dict[str, Any]:
    """Return the last public OKX spot price. Does not import ccxt or orjson."""
    query = urllib.parse.urlencode({"instId": inst_id})
    payload = _get_json(f"https://www.okx.com/api/v5/market/ticker?{query}")
    rows = payload.get("data") or []
    if not rows:
        raise ValueError(f"OKX returned no ticker for {inst_id}")
    row = rows[0]
    price = float(row["last"])
    open_px = float(row.get("open24h") or price)
    return {
        "symbol": inst_id,
        "price": price,
        "previous": open_px,
        "previous_label": "24-hour open",
        "currency": "USD",
        "source": "OKX public ticker",
        "as_of": _now(),
        "live": True,
    }


def fetch_polymarket_quote() -> dict[str, Any]:
    """Return one liquid public Polymarket YES quote, or a plain unavailable result."""
    try:
        markets = _get_json(
            "https://gamma-api.polymarket.com/markets?limit=12&active=true&closed=false"
        )
        if not isinstance(markets, list) or not markets:
            raise ValueError("Gamma returned no open markets")
        chosen = None
        token_id = None
        for market in markets:
            raw_tokens = market.get("clobTokenIds")
            tokens = json.loads(raw_tokens) if isinstance(raw_tokens, str) else raw_tokens
            prices = market.get("outcomePrices")
            if isinstance(prices, str):
                prices = json.loads(prices)
            if not tokens or not prices:
                continue
            yes = float(prices[0])
            if 0.05 <= yes <= 0.95:
                chosen = market
                token_id = str(tokens[0])
                break
        if chosen is None or token_id is None:
            chosen = markets[0]
            raw_tokens = chosen.get("clobTokenIds")
            tokens = json.loads(raw_tokens) if isinstance(raw_tokens, str) else raw_tokens
            token_id = str(tokens[0]) if tokens else ""
        if not token_id:
            raise ValueError("selected market has no public CLOB token")
        book = _get_json(
            "https://clob.polymarket.com/book?" + urllib.parse.urlencode({"token_id": token_id})
        )
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        bid = float(bids[-1]["price"]) if bids else None
        ask = float(asks[-1]["price"]) if asks else None
        last = book.get("last_trade_price")
        mid = None
        if bid is not None and ask is not None:
            mid = (bid + ask) / 2
        elif last is not None:
            mid = float(last)
        if mid is None:
            raise ValueError("CLOB book has no usable price")
        question = str(chosen.get("question") or chosen.get("slug") or "Polymarket contract")
        previous = None
        if last is not None:
            last_px = float(last)
            # A stale last trade far from the current book is not a usable prior print.
            if mid > 0 and abs(last_px - float(mid)) / float(mid) <= 0.25:
                previous = last_px
        return {
            "symbol": question[:80],
            "token_id": token_id,
            "price": float(mid),
            "bid": bid,
            "ask": ask,
            "previous": previous,
            "currency": "USD",
            "source": "Polymarket Gamma and CLOB public APIs",
            "as_of": _now(),
            "live": True,
            "available": True,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("Polymarket public quotes unavailable: %s", exc)
        return {
            "symbol": "Polymarket",
            "price": None,
            "currency": "USD",
            "source": "Polymarket public APIs",
            "as_of": _now(),
            "live": False,
            "available": False,
            "error": "Public Polymarket data cannot be used right now. No fills are invented.",
        }


def fetch_desk_quotes() -> dict[str, Any]:
    """Fetch the three watched markets plus USD/HKD. Failures stay labeled."""
    fx = fetch_usd_hkd()
    quotes: dict[str, Any] = {"fx": fx, "markets": {}}
    try:
        quotes["markets"]["stocks"] = fetch_yahoo_last("AAPL")
        quotes["markets"]["stocks"]["label"] = "AAPL"
    except Exception as exc:  # noqa: BLE001
        quotes["markets"]["stocks"] = {
            "symbol": "AAPL",
            "label": "AAPL",
            "price": None,
            "currency": "USD",
            "source": "Yahoo Finance public chart",
            "live": False,
            "error": f"Public stock quote unavailable: {exc}",
            "as_of": _now(),
        }
    try:
        quotes["markets"]["crypto"] = fetch_okx_last("BTC-USDT")
        quotes["markets"]["crypto"]["label"] = "BTC-USDT"
    except Exception as exc:  # noqa: BLE001
        quotes["markets"]["crypto"] = {
            "symbol": "BTC-USDT",
            "label": "BTC-USDT",
            "price": None,
            "currency": "USD",
            "source": "OKX public ticker",
            "live": False,
            "error": f"Public crypto quote unavailable: {exc}",
            "as_of": _now(),
        }
    quotes["markets"]["polymarket"] = fetch_polymarket_quote()
    quotes["markets"]["polymarket"]["label"] = quotes["markets"]["polymarket"].get("symbol") or "Polymarket"
    return quotes
