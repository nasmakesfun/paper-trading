"""Plug-in strategies. Pure functions: DataFrame in, signals out.

No network calls and no trades executed here. Each strategy returns a
list of signal dicts: {"side": "buy" | "sell", "qty_pct": float,
"reason": str}. An empty list means no signal. futures_trend also
sets "row" so the backtest executes the signal at the bar it was
evaluated on.
"""
from __future__ import annotations

import logging

import pandas as pd

from .config import Quote

log = logging.getLogger(__name__)

MIN_LIQUIDITY_USDT = 10_000.0
MEME_QTY_PCT = 0.10
FUTURES_QTY_PCT = 0.20


def meme_momentum_rugfilter(df: pd.DataFrame, quote: Quote) -> list[dict]:
    """Buy only on momentum with a liquidity floor, else no signal."""
    if df is None or len(df) < 21:
        log.info("meme_momentum: not enough bars (%s)", 0 if df is None else len(df))
        return []
    if quote is None:
        log.info("meme_momentum: no quote")
        return []
    if quote.liquidity_usdt < MIN_LIQUIDITY_USDT:
        log.info(
            "meme_momentum: %s rejected, liquidity %.0f below %.0f USDT floor",
            quote.symbol, quote.liquidity_usdt, MIN_LIQUIDITY_USDT,
        )
        return []
    close = df["close"].iloc[-1]
    mean20 = df["close"].iloc[-20:].mean()
    volume_rising = df["volume"].iloc[-1] > df["volume"].iloc[-2]
    if close > mean20 and volume_rising:
        return [{
            "side": "buy",
            "qty_pct": MEME_QTY_PCT,
            "reason": "close above 20-period mean, volume rising",
        }]
    log.info(
        "meme_momentum: no signal, close %.4g vs mean20 %.4g, volume rising %s",
        close, mean20, volume_rising,
    )
    return []


def futures_trend(df: pd.DataFrame) -> list[dict]:
    """Buy on uptrend, sell when price falls below the 20-period SMA."""
    if df is None or len(df) < 51:
        return []
    close = df["close"]
    sma20 = close.rolling(20).mean()
    sma50 = close.rolling(50).mean()
    if close.iloc[-1] > sma20.iloc[-1] and sma50.iloc[-1] > sma50.iloc[-2]:
        return [{
            "side": "buy",
            "qty_pct": FUTURES_QTY_PCT,
            "row": len(df) - 1,
            "reason": "close above 20-period SMA, 50-period SMA rising",
        }]
    if close.iloc[-1] < sma20.iloc[-1]:
        return [{
            "side": "sell",
            "qty_pct": FUTURES_QTY_PCT,
            "row": len(df) - 1,
            "reason": "close below 20-period SMA",
        }]
    return []


STRATEGIES = {
    "meme_momentum": meme_momentum_rugfilter,
    "futures_trend": futures_trend,
}
