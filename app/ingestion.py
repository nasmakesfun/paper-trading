"""Public market data fetchers. Paper only, no keys, no paid APIs.

Every fetcher catches network errors and returns empty or None, never
a made up price. Results are cached in memory for 60 seconds.
"""
from __future__ import annotations

import time

import requests

from .config import Quote

_CACHE: dict[str, tuple[float, object]] = {}
TTL_SECONDS = 60.0

DEXSCREENER_UNAVAILABLE = (
    "unavailable: DexScreener blocked from InstaBox, use proxy Worker later"
)


def _cached(key: str) -> object | None:
    entry = _CACHE.get(key)
    if entry is None:
        return None
    stamp, value = entry
    if time.time() - stamp > TTL_SECONDS:
        del _CACHE[key]
        return None
    return value


def _store(key: str, value: object) -> None:
    _CACHE[key] = (time.time(), value)


def get_binance_klines(symbol: str, timeframe: str = "1h", limit: int = 100):
    """Fetch OHLCV klines from Binance public API via ccxt.

    Returns a DataFrame with columns time, open, high, low, close,
    volume. Returns an empty DataFrame with those columns on any error.
    """
    import pandas as pd

    columns = ["time", "open", "high", "low", "close", "volume"]
    cache_key = f"klines:{symbol}:{timeframe}:{limit}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit
    try:
        import ccxt

        exchange = ccxt.binance({"enableRateLimit": True})
        rows = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    except Exception:
        return pd.DataFrame(columns=columns)
    if not rows:
        return pd.DataFrame(columns=columns)
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"], unit="ms")
    _store(cache_key, df)
    return df


def get_mark_price(symbol: str) -> float | None:
    """Latest traded price for a Binance symbol, or None on any error."""
    cache_key = f"mark:{symbol}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        import ccxt

        exchange = ccxt.binance({"enableRateLimit": True})
        ticker = exchange.fetch_ticker(symbol)
        price = ticker.get("last") or ticker.get("close")
    except Exception:
        return None
    if price is None:
        return None
    value = float(price)
    _store(cache_key, value)
    return value


def get_funding_rate(symbol: str) -> float | None:
    """Current funding rate for a Binance perpetual symbol, or None."""
    cache_key = f"funding:{symbol}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        import ccxt

        exchange = ccxt.binance({"enableRateLimit": True})
        data = exchange.fetch_funding_rate(symbol)
        rate = data.get("fundingRate")
    except Exception:
        return None
    if rate is None:
        return None
    value = float(rate)
    _store(cache_key, value)
    return value


def get_meme_price_coingecko(coin_id: str) -> Quote | None:
    """Spot price for a CoinGecko coin id, or None on any error."""
    cache_key = f"coingecko:{coin_id}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        resp = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={
                "ids": coin_id,
                "vs_currencies": "usd",
                "include_24hr_vol": "true",
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json().get(coin_id)
    except Exception:
        return None
    if not data or data.get("usd") is None:
        return None
    quote = Quote(
        symbol=coin_id,
        price=float(data["usd"]),
        volume_24h_usdt=float(data.get("usd_24h_vol") or 0.0),
        source="coingecko",
    )
    _store(cache_key, quote)
    return quote


def get_meme_price_birdeye(mint: str) -> Quote | None:
    """Spot price for a Solana mint from Birdeye public API, or None.

    The public endpoint may reject unauthenticated calls. That is a
    normal failure here, reported as None, not as a guessed price.
    """
    cache_key = f"birdeye:{mint}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        resp = requests.get(
            "https://public-api.birdeye.so/defi/price",
            params={"address": mint},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json().get("data") or {}
    except Exception:
        return None
    if data.get("value") is None:
        return None
    quote = Quote(symbol=mint, price=float(data["value"]), source="birdeye")
    _store(cache_key, quote)
    return quote


def get_dexscreener_price(pair_address: str) -> tuple[Quote | None, str]:
    """DexScreener lookup, currently a stub that returns no data.

    DexScreener cannot be reached from InstaBox, so this returns None
    plus the reason instead of a fake quote. A Cloudflare Worker proxy
    will replace this stub later.
    """
    return None, DEXSCREENER_UNAVAILABLE
