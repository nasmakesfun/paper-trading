"""Public market data fetchers. Paper only, no keys, no paid APIs.

Every fetcher catches network errors and returns empty or None, never
a made up price. Results are cached in memory for 60 seconds.
"""
from __future__ import annotations

import os
import time

import requests

from .config import DEFAULT_CONFIG, Quote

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


def _proxy_base() -> str:
    return os.environ.get("DATA_PROXY_URL", DEFAULT_CONFIG.data_proxy_url).rstrip("/")


def _quote_from_pair(pair: dict) -> Quote | None:
    price = (pair.get("priceUsd") or pair.get("priceNative"))
    if price is None:
        return None
    base = pair.get("baseToken") or {}
    quote = pair.get("quoteToken") or {}
    liquidity = pair.get("liquidity") or {}
    volume = pair.get("volume") or {}
    return Quote(
        symbol=f"{base.get('symbol', '')}/{quote.get('symbol', '')}".strip("/"),
        price=float(price),
        liquidity_usdt=float(liquidity.get("usd") or 0.0),
        volume_24h_usdt=float(volume.get("h24") or 0.0),
        source="dexscreener-via-proxy",
    )


def get_dexscreener_price(pair_address: str) -> tuple[Quote | None, str]:
    """DexScreener lookup for one pair, via the Cloudflare Worker proxy.

    The proxy runs on Cloudflare's edge and fetches DexScreener from
    there, because InstaBox cannot resolve DexScreener directly.
    Returns (Quote, "") on success, or (None, reason) on any failure,
    never a made up price.
    """
    cache_key = f"dexscreener:pair:{pair_address}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        resp = requests.get(
            f"{_proxy_base()}/dexscreener/latest/dex/pairs/solana/{pair_address}",
            timeout=15,
        )
        resp.raise_for_status()
        pairs = resp.json().get("pairs") or []
    except Exception as exc:
        return None, f"unavailable: proxy DexScreener error: {exc}"
    if not pairs:
        return None, "unavailable: DexScreener returned no pair for this address"
    quote = _quote_from_pair(pairs[0])
    if quote is None:
        return None, "unavailable: DexScreener pair had no price"
    result = (quote, "")
    _store(cache_key, result)
    return result


def get_dexscreener_token_pairs(token_address: str) -> tuple[list[Quote], str]:
    """All DexScreener pairs for a token mint, via the proxy.

    Uses the v1 token-pairs endpoint. Returns (quotes, "") sorted by
    liquidity descending, or ([], reason) on failure.
    """
    cache_key = f"dexscreener:token:{token_address}"
    hit = _cached(cache_key)
    if hit is not None:
        return hit  # type: ignore[return-value]
    try:
        resp = requests.get(
            f"{_proxy_base()}/dexscreener/token-pairs/v1/solana/{token_address}",
            timeout=15,
        )
        resp.raise_for_status()
        pairs = resp.json()
    except Exception as exc:
        return [], f"unavailable: proxy DexScreener error: {exc}"
    if not isinstance(pairs, list) or not pairs:
        return [], "unavailable: DexScreener returned no pairs for this token"
    quotes = [q for q in (_quote_from_pair(p) for p in pairs) if q is not None]
    quotes.sort(key=lambda q: q.liquidity_usdt, reverse=True)
    result = (quotes, "")
    _store(cache_key, result)
    return result
