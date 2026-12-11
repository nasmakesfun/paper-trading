"""Streamlit dashboard. Paper only, no real money.

Run from the repo root:
    streamlit run app/app.py --server.port 8501 --server.address 0.0.0.0
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from app import backtest, ingestion, journal
from app.config import DEFAULT_CONFIG, Quote, Rejection, Trade
from app.portfolio import Portfolio
from app.risk import RiskManager
from app.strategies import futures_trend

CFG = DEFAULT_CONFIG


def _get_state():
    """Session-owned portfolio and risk manager, created once."""
    if "portfolio" not in st.session_state:
        st.session_state["portfolio"] = Portfolio(CFG)
        st.session_state["risk"] = RiskManager(CFG)
    return st.session_state["portfolio"], st.session_state["risk"]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rows_to_frame(rows):
    """Accept Trade/Rejection dataclasses or dicts, return a DataFrame or None."""
    if not rows:
        return None
    dicts = []
    for row in rows:
        if isinstance(row, dict):
            dicts.append(row)
        elif hasattr(row, "__dict__"):
            dicts.append(dict(row.__dict__))
        else:
            dicts.append({"value": row})
    return pd.DataFrame(dicts)


def _safe(fn, label):
    """Run a network or DB call, return None and show why it failed."""
    try:
        return fn()
    except Exception as exc:  # network down, DB missing, API error
        st.warning(f"{label} unavailable: {exc}")
        return None


def _live_prices():
    st.subheader("Live prices")
    btc_mark = _safe(lambda: ingestion.get_mark_price("BTCUSDT"), "BTC mark price")
    funding = _safe(lambda: ingestion.get_funding_rate("BTCUSDT"), "BTC funding rate")
    sol = _safe(lambda: ingestion.get_meme_price_coingecko("solana"), "SOL price")
    c1, c2, c3 = st.columns(3)
    c1.metric("BTCUSDT mark", f"{btc_mark:,.2f}" if btc_mark else "unavailable",
              help="Source: Binance public API")
    c2.metric("BTC funding rate", f"{funding:.4%}" if funding is not None else "unavailable",
              help="Source: Binance public API")
    c3.metric("SOL price", f"${sol.price:,.2f}" if sol else "unavailable",
              help=f"Source: CoinGecko ({sol.source})" if sol else "Source: CoinGecko")


def _portfolio_summary(portfolio):
    st.subheader("Portfolio")
    btc_mark = _safe(lambda: ingestion.get_mark_price("BTCUSDT"), "BTC mark price")
    marks = {"BTCUSDT": btc_mark} if btc_mark else {}
    try:
        equity = portfolio.equity(marks)
    except Exception as exc:
        st.warning(f"Equity unavailable: {exc}")
        equity = None
    try:
        wallets = portfolio.to_dict()
    except Exception:
        wallets = {}
    c1, c2, c3 = st.columns(3)
    c1.metric("Meme wallet (USDT)",
              f"{wallets.get('meme_cash', CFG.meme_wallet_usdt):,.2f}")
    c2.metric("Futures wallet (USDT)",
              f"{wallets.get('futures_cash', CFG.futures_wallet_usdt):,.2f}")
    c3.metric("Total equity (USDT)",
              f"{equity:,.2f}" if equity is not None else "unavailable",
              help="Live BTC mark price when reachable, else last cached")


def _equity_curve():
    st.subheader("Equity curve")
    history = _safe(lambda: journal.get_equity_history(CFG), "Equity history")
    if history:
        frame = pd.DataFrame(history)
        if "time" in frame.columns and "equity_usdt" in frame.columns:
            frame = frame.set_index("time")[["equity_usdt"]]
            st.line_chart(frame)
            return
    st.line_chart(pd.DataFrame(
        {"equity": [CFG.meme_wallet_usdt + CFG.futures_wallet_usdt]}))
    st.caption("No journal history yet, showing starting equity.")


def _stats_row():
    st.subheader("Stats")
    trades = _safe(lambda: journal.list_trades(CFG, 1000), "Trade list") or []
    stats = backtest.stats(trades) if trades else None
    labels = [("Win rate", "win_rate", "{:.1%}"), ("Profit factor", "profit_factor", "{:.2f}"),
              ("Max drawdown", "max_drawdown", "{:.2f}"), ("Expectancy", "expectancy", "{:.2f}")]
    cols = st.columns(len(labels) + 1)
    for col, (label, key, fmt) in zip(cols, labels):
        value = "-" if not stats else fmt.format(stats.get(key, 0))
        col.metric(label, value)
    cols[-1].metric("Trades", stats.get("n_trades", 0) if stats else 0)


def _trades_tables():
    st.subheader("Trades")
    trades = _safe(lambda: journal.list_trades(CFG, 100), "Trade list")
    frame = _rows_to_frame(trades)
    st.dataframe(frame) if frame is not None else st.caption("No trades yet.")
    st.subheader("Rejections")
    rejects = _safe(lambda: journal.list_rejections(CFG, 100), "Rejection list")
    frame = _rows_to_frame(rejects)
    st.dataframe(frame) if frame is not None else st.caption("No rejections yet.")


def _record_rejection(market, symbol, reason):
    _safe(lambda: journal.record_rejection(
        CFG, Rejection(time=_now(), market=market, symbol=symbol, reason=reason)),
        "Rejection log")


def _demo_trade(portfolio, risk):
    st.subheader("Demo trade")
    if getattr(risk, "kill_switch", False):
        st.error("Kill switch is tripped. Demo trades are blocked.")
        return
    with st.form("demo_trade"):
        market = st.selectbox("Market", ["meme", "futures"])
        symbol = st.text_input(
            "Symbol (futures: BTCUSDT, meme: CoinGecko id, e.g. solana)",
            "BTCUSDT" if market == "futures" else "solana")
        side = st.selectbox("Side", ["buy", "sell"])
        qty = st.number_input("Quantity", min_value=0.0, value=0.01, step=0.01)
        submit = st.form_submit_button("Run demo trade")
    if not submit:
        return
    quote = _safe(lambda: _fetch_quote(market, symbol), "Quote")
    if quote is None:
        st.error("No quote available, trade not executed.")
        return
    notional = quote.price * qty
    try:
        equity = portfolio.equity({symbol: quote.price})
    except Exception:
        equity = CFG.meme_wallet_usdt + CFG.futures_wallet_usdt
    ok, reason = risk.check_order(market, notional, equity)
    if not ok:
        st.error(f"Rejected by risk manager: {reason}")
        _record_rejection(market, symbol, reason)
        return
    pos = portfolio.positions.get(symbol)
    avg_price = pos["avg_price"] if pos else 0.0
    pos_side = pos["side"] if pos else None
    try:
        if market == "futures" and side == "buy" and pos_side == "short":
            fill = portfolio.close_short(market, quote, qty)
            trade_side, closed = "short", True
            pnl = (avg_price - fill.fill_price) * qty - fill.fee_usdt
        elif market == "futures" and side == "sell" and pos_side != "long":
            fill = portfolio.open_short(market, quote, qty)
            trade_side, closed, pnl = "short", False, 0.0
        elif side == "buy":
            fill = portfolio.buy(market, quote, qty)
            trade_side, closed, pnl = "buy", False, 0.0
        else:
            fill = portfolio.sell(market, quote, qty)
            trade_side, closed = "buy", True
            pnl = (fill.fill_price - avg_price) * qty - fill.fee_usdt
    except Exception as exc:
        st.error(f"Portfolio error: {exc}")
        return
    if fill.rejected:
        st.error(f"Rejected: {fill.reject_reason}")
        _record_rejection(market, symbol, fill.reject_reason)
        return
    try:
        journal.record_trade(CFG, Trade(
            market=market, symbol=symbol, side=trade_side, qty=qty,
            entry_price=fill.fill_price, entry_time=_now(),
            pnl_usdt=pnl, fee_usdt=fill.fee_usdt,
            slippage_pct=fill.slippage_pct, reason="demo trade",
            status="closed" if closed else "open",
        ))
    except Exception as exc:
        st.error(f"Could not record trade: {exc}")
        return
    st.success(f"Filled {side} {qty} {symbol} at {fill.fill_price:,.4f} "
               f"(slippage {fill.slippage_pct:.2%}, fee {fill.fee_usdt:.2f} USDT)")


def _fetch_quote(market, symbol):
    if market == "futures":
        mark = ingestion.get_mark_price(symbol)
        return Quote(symbol=symbol, price=mark, source="binance") if mark else None
    return ingestion.get_meme_price_coingecko(symbol.lower())


def _backtest_panel():
    st.subheader("Backtest")
    if st.button("Run walk-forward backtest (BTC 1h, futures_trend)"):
        # 300 klines so each of the 3 folds has 100 rows: futures_trend
        # needs 51 bars before it can signal at all.
        df = _safe(lambda: ingestion.get_binance_klines("BTCUSDT", "1h", 300),
                   "BTC klines")
        if df is None or df.empty:
            st.error("No klines available, backtest not run.")
            return
        result = _safe(lambda: backtest.run_walk_forward(df, futures_trend, CFG),
                       "Walk-forward backtest")
        if result is None:
            return
        folds = result.get("folds") if isinstance(result, dict) else result
        if folds:
            st.dataframe(pd.DataFrame(folds))
        if isinstance(result, dict):
            st.metric("Total backtest PnL", f"{result.get('total_pnl', 0):,.2f}")
        trades = result.get("trades", []) if isinstance(result, dict) else []
        fragility = _safe(lambda: backtest.fragility_test(trades), "Fragility test")
        if fragility is not None:
            st.json(fragility)


def _kill_switch(risk):
    st.subheader("Kill switch")
    tripped = bool(getattr(risk, "kill_switch", False))
    st.write("Status: TRIPPED" if tripped else "Status: armed")
    if st.button("Trip kill switch" if not tripped else "Reset kill switch"):
        if not tripped:
            risk.trip("manual trip from dashboard")
        else:
            risk.reset()
        st.rerun()


def main():
    st.set_page_config(page_title="Paper Trading", layout="wide")
    st.title("Paper Trading (Paper Only, Tanpa Uang Sungguhan)")
    st.caption("Simulasi tanpa uang sungguhan. Tanpa exchange key, tanpa API berbayar.")
    _safe(lambda: journal.init_db(CFG), "Journal DB")
    portfolio, risk = _get_state()
    _portfolio_summary(portfolio)
    _equity_curve()
    _stats_row()
    _trades_tables()
    _live_prices()
    _demo_trade(portfolio, risk)
    _backtest_panel()
    _kill_switch(risk)


if __name__ == "__main__":
    main()
