"""Walk-forward backtest with a fragility test. Paper only.

The strategy function receives a whole fold slice and returns signal
dicts {side, qty_pct, row, price} for every regime change in that
slice, so one fold produces many trades instead of one. Signals are
executed in row order through Portfolio (isolated margin, short
support) with RiskManager limits (max 20% of equity per position,
daily loss limit, kill switch) enforced on every order.

Liquidation is checked at every bar close against the open position.
Funding is charged per bar held at the given funding rate (0 by
default: klines carry no funding data, so no funding is invented).
Exits always close the full open position; qty_pct only sizes
entries. No fitting happens: the first 70 percent is run as
in-sample folds and the last 30 percent as out-of-sample, reported
per fold with win rate, profit factor, max drawdown and expectancy.
"""
from __future__ import annotations

from .config import Config, Quote, Trade
from .engine import apply_funding
from .portfolio import Portfolio
from .risk import RiskManager

BTC_LIQUIDITY_USDT = 10_000_000.0

# BTCUSDT perps are deep: use a large known liquidity so the engine
# charges its base ~0.5% slippage. The default Quote liquidity of 0
# means "unknown, treat as microcap" and would charge 7% per fill,
# which is wrong for BTC and silently eats ~14% per round trip.


def _close_at(df, row: int) -> float:
    return float(df.iloc[row]["close"])


def _time_at(df, row: int) -> str:
    if "time" in df.columns:
        return str(df.iloc[row]["time"])
    return ""


def _run_slice(df_slice, strategy_fn, cfg: Config, funding_rate: float = 0.0,
               warmup_bars: int = 0) -> list[Trade]:
    """Run one fold slice and return the trades it produced.

    df_slice may start with warmup_bars of history used only to warm
    up indicators. Signals from the warmup are dropped and the rest
    are remapped to fold-local rows, so trading starts at bar 0 of
    the fold instead of after 50 dead bars.
    """
    if warmup_bars > 0:
        eff = df_slice.iloc[warmup_bars:].reset_index(drop=True)
        raw_signals = strategy_fn(df_slice) or []
        signals = []
        for s in raw_signals:
            row = int(s.get("row", 0))
            if row < warmup_bars:
                continue
            s = dict(s)
            s["row"] = row - warmup_bars
            signals.append(s)
    else:
        eff = df_slice
        signals = strategy_fn(df_slice) or []
    df_slice = eff
    n = len(df_slice)
    if n == 0:
        return []
    symbol = cfg.binance_symbol
    portfolio = Portfolio(cfg)
    risk = RiskManager(cfg)
    signals = sorted(signals, key=lambda s: int(s.get("row", 0)))
    by_row: dict[int, list[dict]] = {}
    for signal in signals:
        row = max(0, min(int(signal.get("row", 0)), n - 1))
        by_row.setdefault(row, []).append(signal)

    trades: list[Trade] = []
    open_trade: Trade | None = None
    open_row: int = 0

    def _close_open(row: int, price: float, reason: str, liquidated: bool = False) -> None:
        nonlocal open_trade
        if open_trade is None:
            return
        pos = portfolio.positions.get(symbol)
        if pos is None:
            open_trade = None
            return
        qty = pos["qty"]
        hours = max(row - open_row, 0) * 1.0  # 1h bars
        if liquidated:
            fill = portfolio.liquidate(symbol, price)
            pnl = open_trade.pnl_usdt = (
                (price - open_trade.entry_price) * qty
                if open_trade.side == "buy"
                else (open_trade.entry_price - price) * qty
            )
            open_trade.funding_usdt = 0.0
            fill_price = price
        elif open_trade.side == "buy":
            quote = Quote(symbol=symbol, price=price, liquidity_usdt=BTC_LIQUIDITY_USDT, source="binance")
            fill = portfolio.sell("futures", quote, qty)
            if fill.rejected:
                return
            funding_paid = apply_funding(
                open_trade.entry_price * qty, funding_rate, hours
            )
            pnl = (fill.fill_price - open_trade.entry_price) * qty - fill.fee_usdt - funding_paid
            open_trade.funding_usdt = funding_paid
            fill_price = fill.fill_price
            open_trade.fee_usdt += fill.fee_usdt
        else:  # short
            quote = Quote(symbol=symbol, price=price, liquidity_usdt=BTC_LIQUIDITY_USDT, source="binance")
            fill = portfolio.close_short(
                "futures", quote, qty,
                funding_rate=funding_rate, hours_held=hours,
            )
            if fill.rejected:
                return
            funding_paid = -apply_funding(
                open_trade.entry_price * qty, funding_rate, hours
            )
            pnl = (open_trade.entry_price - fill.fill_price) * qty - fill.fee_usdt - funding_paid
            open_trade.funding_usdt = funding_paid
            fill_price = fill.fill_price
            open_trade.fee_usdt += fill.fee_usdt
        open_trade.exit_price = fill_price
        open_trade.exit_time = _time_at(df_slice, row)
        open_trade.pnl_usdt = pnl
        open_trade.status = "closed"
        open_trade.reason = reason
        trades.append(open_trade)
        risk.record_daily_pnl(pnl)
        open_trade = None

    def _open(row: int, side: str, qty_pct: float, price: float, reason: str) -> None:
        nonlocal open_trade, open_row
        equity = portfolio.equity({symbol: price})
        notional = qty_pct * equity
        qty = notional / price if price > 0 else 0.0
        if qty <= 0:
            return
        ok, why = risk.check_order("futures", notional, equity)
        if not ok:
            return
        quote = Quote(symbol=symbol, price=price, liquidity_usdt=BTC_LIQUIDITY_USDT, source="binance")
        if side == "buy":
            fill = portfolio.buy("futures", quote, qty)
        else:
            fill = portfolio.open_short("futures", quote, qty)
        if fill.rejected:
            return
        open_trade = Trade(
            market="futures",
            symbol=symbol,
            side=side,
            qty=qty,
            entry_price=fill.fill_price,
            entry_time=_time_at(df_slice, row),
            fee_usdt=fill.fee_usdt,
            slippage_pct=fill.slippage_pct,
            reason=reason,
            status="open",
        )
        open_row = row

    for row in range(n):
        price = _close_at(df_slice, row)
        if open_trade is not None and portfolio.is_liquidated(symbol, price):
            _close_open(row, price, "liquidated", liquidated=True)
        for signal in by_row.get(row, []):
            side = str(signal.get("side", "")).lower()
            if side not in ("buy", "sell"):
                continue
            sig_price = float(signal.get("price") or price)
            qty_pct = float(signal.get("qty_pct") or 0.0)
            reason = str(signal.get("reason", ""))
            if side == "buy":
                if open_trade is not None and open_trade.side == "short":
                    _close_open(row, sig_price, "cover short: " + reason)
                if open_trade is None and qty_pct > 0:
                    _open(row, "buy", qty_pct, sig_price, reason)
            else:  # sell
                if open_trade is not None and open_trade.side == "buy":
                    _close_open(row, sig_price, "exit long: " + reason)
                elif open_trade is None and qty_pct > 0:
                    _open(row, "short", qty_pct, sig_price, reason)
    if open_trade is not None:
        _close_open(n - 1, _close_at(df_slice, n - 1), "slice end")
    return trades


def run_walk_forward(df, strategy_fn, cfg: Config, funding_rate: float = 0.0) -> dict:
    """Split df into 3 folds, run each, report per-fold PnL and stats.

    Folds 1 and 2 cover roughly the first 70 percent of rows, fold 3
    the last 30 percent as out-of-sample. Each fold starts fresh.
    """
    n = len(df)
    if n == 0:
        return {"folds": [], "total_pnl": 0.0, "trades": [], "n_trades": 0,
                "stats": stats([])}
    bounds = [0, n // 3, 2 * n // 3, n]
    folds: list[dict] = []
    all_trades: list[Trade] = []
    for i in range(3):
        start, end = bounds[i], bounds[i + 1]
        # 60 bars of warmup history so indicators are ready at the
        # first bar of the fold; warmup bars themselves never trade.
        ws = max(0, start - 60)
        fold_input = df.iloc[ws:end]
        fold_trades = _run_slice(
            fold_input, strategy_fn, cfg,
            funding_rate=funding_rate, warmup_bars=start - ws,
        )
        fold_stats = stats(fold_trades)
        folds.append(
            {
                "fold": i + 1,
                "rows": (start, end),
                "out_of_sample": i == 2,
                "n_trades": len(fold_trades),
                "pnl_usdt": fold_stats["total_pnl"],
                "win_rate": fold_stats["win_rate"],
                "profit_factor": fold_stats["profit_factor"],
                "max_drawdown": fold_stats["max_drawdown"],
                "expectancy": fold_stats["expectancy"],
            }
        )
        all_trades.extend(fold_trades)
    total_pnl = sum(t.pnl_usdt for t in all_trades)
    return {
        "folds": folds,
        "total_pnl": total_pnl,
        "trades": all_trades,
        "n_trades": len(all_trades),
        "stats": stats(all_trades),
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
