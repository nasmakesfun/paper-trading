"""Smoke tests. Plain asserts, no pytest dependency.

Run from the repo root: python3 tests/test_smoke.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from app import backtest, engine
from app.config import DEFAULT_CONFIG, Quote
from app.strategies import futures_trend


def _bars(n=60, rising=True):
    step = 1.0 if rising else -1.0
    closes = [100.0 + step * i for i in range(n)]
    return pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=n, freq="h"),
        "open": closes, "high": closes, "low": closes,
        "close": closes, "volume": [1000.0 + i for i in range(n)],
    })


def main():
    cfg = DEFAULT_CONFIG

    # Oversized order on a tiny pool is rejected, not filled.
    quote = Quote(symbol="MICRO", price=1.0, liquidity_usdt=100.0, source="test")
    fill = engine.simulate_market_order(quote, "buy", 10.0, cfg)
    assert fill.rejected, "order above 1% of liquidity must be rejected"

    # Stats on an empty journal must not crash.
    stats = backtest.stats([])
    assert stats["n_trades"] == 0
    assert stats["total_pnl"] == 0

    # Trend strategy returns a signal list on rising bars.
    signals = futures_trend(_bars())
    assert isinstance(signals, list)
    assert signals and signals[0]["side"] == "buy"

    print("smoke tests passed")


if __name__ == "__main__":
    main()
