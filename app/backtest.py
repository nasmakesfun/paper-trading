"""Walk-forward backtest with a fragility test. Paper only.

The strategy function receives a DataFrame slice and returns signal
dicts {side, qty_pct}, optionally with row (position in the slice)
and price. Signals without a row execute in order at successive
closes. No fitting happens: the first 70 percent is run as in-sample
folds and the last 30 percent as out-of-sample, reported per fold.
"""
from __future__ import annotations

from .config import Config, Quote, Trade
from .engine import simulate_market_order
from .portfolio import Portfolio


def _close_at(df, row: int) -> float:
    return float(df.iloc[row]["close"])


def _time_at(df, row: int) -> str:
    if "time" in df.columns:
        return str(df.iloc[row]["time"])
    return ""


def _run_slice(df_slice, strategy_fn, cfg: Config) -> list[Trade]:
    """Run one fold slice and return the trades it produced."""
    portfolio = Portfolio(cfg)
    trades: list[Trade] = []
    open_trade: Trade | None = None
    n = len(df_slice)
    if n == 0:
        return trades
    signals = strategy_fn(df_slice) or []
    pointer = 0
    for signal in signals:
        side = str(signal.get("side", "")).lower()
        if side not in ("buy", "sell"):
            continue
        row = signal.get("row", pointer)
        row = max(0, min(int(row), n - 1))
        pointer = row + 1
        price = float(signal.get("price") or _close_at(df_slice, row))
        qty_pct = float(signal.get("qty_pct") or 0.0)
        if qty_pct <= 0:
            continue
        quote = Quote(symbol=cfg.binance_symbol, price=price)
        if side == "buy":
            equity = portfolio.equity({cfg.binance_symbol: price})
            qty = qty_pct * equity / price
            fill = simulate_market_order(
                quote, "buy", qty, cfg, fee_bps=cfg.cex_fee_bps
            )
            if fill.rejected:
                continue
            portfolio.buy("futures", quote, qty)
            open_trade = Trade(
                market="futures",
                symbol=cfg.binance_symbol,
                side="buy",
                qty=qty,
                entry_price=fill.fill_price,
                entry_time=_time_at(df_slice, row),
                fee_usdt=fill.fee_usdt,
                slippage_pct=fill.slippage_pct,
                status="open",
            )
        else:
            pos = portfolio.positions.get(cfg.binance_symbol)
            if pos is None:
                continue
            qty = pos["qty"] * qty_pct if qty_pct <= 1 else pos["qty"]
            fill = simulate_market_order(
                quote, "sell", qty, cfg, fee_bps=cfg.cex_fee_bps
            )
            if fill.rejected:
                continue
            pnl = (fill.fill_price - pos["avg_price"]) * qty - fill.fee_usdt
            portfolio.sell("futures", quote, qty)
            if open_trade is not None:
                open_trade.exit_price = fill.fill_price
                open_trade.exit_time = _time_at(df_slice, row)
                open_trade.pnl_usdt = pnl
                open_trade.fee_usdt += fill.fee_usdt
                open_trade.status = "closed"
                trades.append(open_trade)
                open_trade = None
    if open_trade is not None:
        last_price = _close_at(df_slice, n - 1)
        pos = portfolio.positions.get(cfg.binance_symbol)
        if pos is not None:
            open_trade.pnl_usdt = (last_price - open_trade.entry_price) * pos["qty"]
        trades.append(open_trade)
    return trades


def run_walk_forward(df, strategy_fn, cfg: Config) -> dict:
    """Split df into 3 folds, run each, report per-fold PnL.

    Folds 1 and 2 cover roughly the first 70 percent of rows, fold 3
    the last 30 percent as out-of-sample. Each fold starts fresh.
    """
    n = len(df)
    if n == 0:
        return {"folds": [], "total_pnl": 0.0, "trades": [], "n_trades": 0}
    bounds = [0, n // 3, 2 * n // 3, n]
    folds: list[dict] = []
    all_trades: list[Trade] = []
    for i in range(3):
        start, end = bounds[i], bounds[i + 1]
        fold_df = df.iloc[start:end]
        fold_trades = _run_slice(fold_df, strategy_fn, cfg)
        fold_pnl = sum(t.pnl_usdt for t in fold_trades)
        folds.append(
            {
                "fold": i + 1,
                "rows": (start, end),
                "out_of_sample": i == 2,
                "n_trades": len(fold_trades),
                "pnl_usdt": fold_pnl,
            }
        )
        all_trades.extend(fold_trades)
    total_pnl = sum(t.pnl_usdt for t in all_trades)
    return {
        "folds": folds,
        "total_pnl": total_pnl,
        "trades": all_trades,
        "n_trades": len(all_trades),
    }


def fragility_test(trades: list[Trade]) -> dict:
    """Remove the top 3 PnL trades. PnL must stay non-negative."""
    ranked = sorted(trades, key=lambda t: t.pnl_usdt, reverse=True)
    removed = ranked[:3]
    remaining = ranked[3:]
    pnl_after = sum(t.pnl_usdt for t in remaining)
    original = sum(t.pnl_usdt for t in trades)
    return {
        "original_pnl": original,
        "removed_pnl": sum(t.pnl_usdt for t in removed),
        "n_removed": len(removed),
        "pnl_after_removal": pnl_after,
        "still_non_negative": pnl_after >= 0,
    }


def stats(trades: list[Trade]) -> dict:
    """Trade stats. Safe with zero trades and zero losing trades."""
    n = len(trades)
    if n == 0:
        return {
            "total_pnl": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "max_drawdown": 0.0,
            "expectancy": 0.0,
            "n_trades": 0,
        }
    pnls = [t.pnl_usdt for t in trades]
    total = sum(pnls)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    gross_profit = sum(wins)
    gross_loss = -sum(losses)
    if gross_loss == 0:
        profit_factor = float("inf") if gross_profit > 0 else 0.0
    else:
        profit_factor = gross_profit / gross_loss
    peak = 0.0
    running = 0.0
    max_dd = 0.0
    for p in pnls:
        running += p
        peak = max(peak, running)
        max_dd = max(max_dd, peak - running)
    return {
        "total_pnl": total,
        "win_rate": len(wins) / n,
        "profit_factor": profit_factor,
        "max_drawdown": max_dd,
        "expectancy": total / n,
        "n_trades": n,
    }
