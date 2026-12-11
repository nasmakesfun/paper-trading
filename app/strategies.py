"""Plug-in strategies. Pure functions: DataFrame in, signals out.

Parameters are fixed here and written down, never fitted to the
test data: SMA_FAST 20, SMA_SLOW 50, FUTURES_QTY_PCT 20% of equity,
MEME_QTY_PCT 10%, MIN_LIQUIDITY_USDT 10,000, RUG_SCORE_MAX 40.
No network calls and no trades executed here.

Signal dicts: {"side": "buy" | "sell", "qty_pct": float,
"row": int, "price": float, "reason": str}. An empty list means no
signal. Signals carry a row so the backtest executes each signal at
the bar it was evaluated on, in row order.

Side semantics in the backtest: "buy" opens a long when flat and
covers a short when short; "sell" closes a long when long and opens
a short when flat (futures only). The strategy itself never knows
the position; it only reports what the bars say.
"""
from __future__ import annotations

import logging

import pandas as pd

from .config import Quote
from .risk import risk_score_meme

log = logging.getLogger(__name__)

MIN_LIQUIDITY_USDT = 10_000.0
MEME_QTY_PCT = 0.10
FUTURES_QTY_PCT = 0.20
SMA_FAST = 20
SMA_SLOW = 50
RUG_SCORE_MAX = 40


def _momentum_ok(df: pd.DataFrame, quote: Quote) -> tuple[bool, str]:
    """Shared meme gate: liquidity floor, rug score, momentum."""
    if quote.liquidity_usdt < MIN_LIQUIDITY_USDT:
        return False, (
            f"liquidity {quote.liquidity_usdt:.0f} below "
            f"{MIN_LIQUIDITY_USDT:.0f} USDT floor"
        )
    score, reasons = risk_score_meme(
        quote.liquidity_usdt, quote.volume_24h_usdt
    )
    if score > RUG_SCORE_MAX:
        return False, f"rug score {score} above {RUG_SCORE_MAX}: {'; '.join(reasons)}"
    if len(df) < 21:
        return False, "not enough bars"
    close = df["close"].iloc[-1]
    mean20 = df["close"].iloc[-20:].mean()
    volume_rising = df["volume"].iloc[-1] > df["volume"].iloc[-2]
    if close > mean20 and volume_rising:
        return True, "close above 20-period mean, volume rising"
    return False, (
        f"no momentum: close {close:.4g} vs mean20 {mean20:.4g}, "
        f"volume rising {volume_rising}"
    )


def meme_momentum_rugfilter(df: pd.DataFrame, quote: Quote) -> list[dict]:
    """Buy only on momentum with a liquidity floor, else no signal.

    Evaluates the last bar only; kept for single-pair use and for
    the dashboard. Use meme_momentum_multi for many pairs at once.
    """
    if df is None or quote is None:
        return []
    ok, reason = _momentum_ok(df, quote)
    if not ok:
        log.info("meme_momentum: %s rejected, %s", quote.symbol, reason)
        return []
    return [{
        "side": "buy",
        "qty_pct": MEME_QTY_PCT,
        "row": len(df) - 1,
        "price": float(df["close"].iloc[-1]),
        "reason": reason,
    }]


def meme_momentum_multi(df: pd.DataFrame, quotes: list[Quote]) -> list[dict]:
    """One signal per qualifying pair: loop over the pair list.

    Each quote is gated independently (liquidity floor, rug score,
    momentum on the shared price frame). Returns a buy signal per
    pair that passes, so one call can open many positions.
    """
    signals: list[dict] = []
    if df is None or not quotes:
        return signals
    for quote in quotes:
        if quote is None:
            continue
        ok, reason = _momentum_ok(df, quote)
        if not ok:
            log.info("meme_momentum: %s rejected, %s", quote.symbol, reason)
            continue
        signals.append({
            "side": "buy",
            "qty_pct": MEME_QTY_PCT,
            "symbol": quote.symbol,
            "row": len(df) - 1,
            "price": float(df["close"].iloc[-1]),
            "reason": reason,
        })
    return signals


def futures_trend(df: pd.DataFrame) -> list[dict]:
    """Multi-signal trend scan: one signal per regime change.

    Walks every bar from SMA_SLOW onward with an internal flat/long/
    short state machine, so one call returns many signals instead of
    one. Buy when price is above the fast SMA while the slow SMA is
    rising (opens long, or covers a short); sell when price falls
    below the fast SMA (closes a long, or opens a short when flat).
    A signal is emitted only on a state change, never every bar.
    """
    if df is None or len(df) < SMA_SLOW + 1:
        return []
    close = df["close"]
    sma_fast = close.rolling(SMA_FAST).mean()
    sma_slow = close.rolling(SMA_SLOW).mean()
    signals: list[dict] = []
    state = "flat"  # flat | long | short
    for i in range(SMA_SLOW, len(df)):
        price = float(close.iloc[i])
        fast = sma_fast.iloc[i]
        slow = sma_slow.iloc[i]
        slow_prev = sma_slow.iloc[i - 1]
        if pd.isna(fast) or pd.isna(slow) or pd.isna(slow_prev):
            continue
        uptrend = price > fast and slow > slow_prev
        downtrend = price < fast and slow < slow_prev
        if uptrend and state in ("flat", "short"):
            signals.append({
                "side": "buy",
                "qty_pct": FUTURES_QTY_PCT,
                "row": i,
                "price": price,
                "reason": "close above 20-period SMA, 50-period SMA rising",
            })
            state = "long"
        elif price < fast and state == "long":
            signals.append({
                "side": "sell",
                "qty_pct": FUTURES_QTY_PCT,
                "row": i,
                "price": price,
                "reason": "close below 20-period SMA",
            })
            state = "flat"
        elif downtrend and state == "flat":
            signals.append({
                "side": "sell",
                "qty_pct": FUTURES_QTY_PCT,
                "row": i,
                "price": price,
                "reason": "close below 20-period SMA, 50-period SMA falling",
            })
            state = "short"
    return signals


STRATEGIES = {
    "meme_momentum": meme_momentum_rugfilter,
    "meme_momentum_multi": meme_momentum_multi,
    "futures_trend": futures_trend,
}
