"""Smoke tests. Plain asserts, no pytest dependency.

Run from the repo root: python3 tests/test_smoke.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from app import backtest, engine
from app.config import DEFAULT_CONFIG, Quote
from app.portfolio import Portfolio
from app.strategies import futures_trend, meme_momentum_multi


def _bars(n=60, rising=True):
    step = 1.0 if rising else -1.0
    closes = [100.0 + step * i for i in range(n)]
    return pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=n, freq="h"),
        "open": closes, "high": closes, "low": closes,
        "close": closes, "volume": [1000.0 + i for i in range(n)],
    })


def _oscillating(n=600, leg=60):
    closes = []
    value = 100.0
    for k in range(n // leg + 1):
        for _ in range(leg):
            if len(closes) >= n:
                break
            value += 1.0 if k % 2 == 0 else -1.0
            closes.append(value)
    return pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=n, freq="h"),
        "open": closes, "high": closes, "low": closes,
        "close": closes, "volume": [1000.0 + i for i in range(n)],
    })


def _liquid_quote(price=100.0):
    return Quote(symbol="BTCUSDT", price=price, liquidity_usdt=1_000_000.0,
                 source="test")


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

    # --- Short support in Portfolio ---
    pf = Portfolio(cfg)
    fill = pf.open_short("futures", _liquid_quote(100.0), 1.0)
    assert not fill.rejected, f"open_short rejected: {fill.reject_reason}"
    pos = pf.positions["BTCUSDT"]
    assert pos["side"] == "short" and pos["qty"] == 1.0
    # Isolated margin only: cash fell by margin (notional/3) + fee.
    assert pf.futures_cash < cfg.futures_wallet_usdt
    assert pf.futures_cash > cfg.futures_wallet_usdt - 100.0
    # buy/sell must not touch a short position.
    assert pf.buy("futures", _liquid_quote(100.0), 0.1).rejected
    assert pf.sell("futures", _liquid_quote(100.0), 0.1).rejected
    # Short profits when the price falls.
    fill = pf.close_short("futures", _liquid_quote(90.0), 1.0)
    assert not fill.rejected, f"close_short rejected: {fill.reject_reason}"
    assert "BTCUSDT" not in pf.positions
    assert pf.realised_pnl_usdt > 0, f"short should profit on a fall, got {pf.realised_pnl_usdt}"
    assert pf.futures_cash > cfg.futures_wallet_usdt

    # Short receives funding when the rate is positive (longs pay).
    pf_a = Portfolio(cfg)
    pf_a.open_short("futures", _liquid_quote(100.0), 1.0)
    pf_a.close_short("futures", _liquid_quote(100.0), 1.0,
                     funding_rate=0.01, hours_held=8.0)
    pf_b = Portfolio(cfg)
    pf_b.open_short("futures", _liquid_quote(100.0), 1.0)
    pf_b.close_short("futures", _liquid_quote(100.0), 1.0)
    assert pf_a.realised_pnl_usdt > pf_b.realised_pnl_usdt, (
        "a short must earn funding when the rate is positive"
    )

    # Short liquidates when the mark rises past the threshold.
    pf = Portfolio(cfg)
    pf.open_short("futures", _liquid_quote(100.0), 1.0)
    assert not pf.is_liquidated("BTCUSDT", 110.0)
    assert pf.is_liquidated("BTCUSDT", 135.0)
    fill = pf.liquidate("BTCUSDT", 135.0)
    assert fill is not None and "BTCUSDT" not in pf.positions
    assert pf.realised_pnl_usdt < 0

    # Long liquidates on a fall and cannot be shorted while open.
    pf = Portfolio(cfg)
    pf.buy("futures", _liquid_quote(100.0), 1.0)
    assert pf.open_short("futures", _liquid_quote(100.0), 0.1).rejected
    assert pf.is_liquidated("BTCUSDT", 65.0)
    assert pf.liquidate("BTCUSDT", 65.0) is not None
    assert "BTCUSDT" not in pf.positions

    # --- Multi-signal strategies ---
    df = _oscillating()
    signals = futures_trend(df)
    assert len(signals) >= 7, f"expected many signals, got {len(signals)}"
    rows = [s["row"] for s in signals]
    assert len(set(rows)) == len(rows), "signals must be on distinct bars"
    assert any(s["side"] == "sell" for s in signals)

    quotes = [
        Quote(symbol=f"T{i}", price=1.0, liquidity_usdt=50_000.0,
              volume_24h_usdt=20_000.0, source="test")
        for i in range(3)
    ]
    quotes.append(Quote(symbol="TINY", price=1.0, liquidity_usdt=100.0,
                        volume_24h_usdt=10.0, source="test"))
    meme_signals = meme_momentum_multi(_bars(), quotes)
    assert len(meme_signals) == 3, f"expected 3 meme signals, got {len(meme_signals)}"
    assert all(s["side"] == "buy" for s in meme_signals)
    assert len({s["symbol"] for s in meme_signals}) == 3

    # --- Walk-forward: many trades per fold, longs and shorts ---
    result = backtest.run_walk_forward(df, futures_trend, cfg)
    assert result["n_trades"] >= 8, f"expected >=8 trades, got {result['n_trades']}"
    for fold in result["folds"]:
        assert fold["n_trades"] >= 2, f"fold {fold['fold']} has only {fold['n_trades']} trades"
        for key in ("win_rate", "profit_factor", "max_drawdown", "expectancy"):
            assert key in fold, f"fold missing {key}"
    sides = {t.side for t in result["trades"]}
    assert sides == {"buy", "short"}, f"expected long and short trades, got {sides}"
    assert result["stats"]["n_trades"] == result["n_trades"]
    fragility = backtest.fragility_test(result["trades"])
    assert "pnl_after_removal" in fragility

    print("smoke tests passed")


if __name__ == "__main__":
    main()
