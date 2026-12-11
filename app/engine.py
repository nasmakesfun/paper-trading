"""Honest order simulation. Paper only, no real money.

Slippage grows with order size relative to known liquidity. Unknown
liquidity is treated as microcap and charged the conservative rate.
"""
from __future__ import annotations

from .config import Config, Fill, Quote

MAX_SLIPPAGE_PCT = 0.25
BASE_SLIPPAGE_PCT = 0.005
FUNDING_INTERVAL_HOURS = 8.0


def _reject(quote: Quote, side: str, qty: float, reason: str) -> Fill:
    return Fill(
        symbol=quote.symbol,
        side=side,
        qty=qty,
        requested_price=quote.price,
        fill_price=quote.price,
        slippage_pct=0.0,
        fee_usdt=0.0,
        notional_usdt=0.0,
        rejected=True,
        reject_reason=reason,
    )


def simulate_market_order(
    quote: Quote,
    side: str,
    qty: float,
    cfg: Config,
    fee_bps: float | None = None,
) -> Fill:
    """Simulate a market order against a quote. Never invents a fill.

    Rejects orders larger than cfg.max_order_pct_liquidity of known
    pool liquidity, and orders with a bad side, quantity, or price.
    """
    side = side.lower()
    if side not in ("buy", "sell"):
        return _reject(quote, side, qty, f"invalid side: {side}")
    if qty <= 0:
        return _reject(quote, side, qty, "quantity must be positive")
    if quote.price <= 0:
        return _reject(quote, side, qty, "quote price must be positive")

    notional = qty * quote.price
    liquidity = quote.liquidity_usdt
    if liquidity > 0:
        if notional > cfg.max_order_pct_liquidity * liquidity:
            return _reject(
                quote,
                side,
                qty,
                f"notional {notional:.2f} exceeds "
                f"{cfg.max_order_pct_liquidity:.0%} of liquidity {liquidity:.2f}",
            )
        slippage = min(
            MAX_SLIPPAGE_PCT,
            BASE_SLIPPAGE_PCT + (notional / liquidity) * 0.5,
        )
    else:
        slippage = cfg.microcap_slippage_pct

    if side == "buy":
        fill_price = quote.price * (1 + slippage)
    else:
        fill_price = quote.price * (1 - slippage)
    executed_notional = qty * fill_price
    bps = cfg.dex_fee_bps if fee_bps is None else fee_bps
    fee = executed_notional * bps / 10000.0
    return Fill(
        symbol=quote.symbol,
        side=side,
        qty=qty,
        requested_price=quote.price,
        fill_price=fill_price,
        slippage_pct=slippage,
        fee_usdt=fee,
        notional_usdt=executed_notional,
    )


def simulate_futures_fill(
    quote: Quote,
    side: str,
    qty: float,
    cfg: Config,
    leverage: float | None = None,
    fee_bps: float | None = None,
) -> Fill:
    """Futures market fill. Same slippage rules, CEX fee by default.

    Leverage does not change the fill price. It only matters for the
    liquidation check, so an invalid leverage rejects the order here.
    """
    lev = cfg.futures_leverage if leverage is None else leverage
    if lev <= 0:
        return _reject(quote, side, qty, "leverage must be positive")
    bps = cfg.cex_fee_bps if fee_bps is None else fee_bps
    return simulate_market_order(quote, side, qty, cfg, fee_bps=bps)


def check_liquidation(
    entry_price: float,
    mark_price: float,
    side: str,
    leverage: float,
    maintenance_margin_pct: float,
) -> bool:
    """True when a leveraged position is liquidated at the mark price.

    Long liquidates when mark falls to entry times (1 - 1/leverage +
    maintenance). Short mirrors that band upward.
    """
    if entry_price <= 0 or mark_price <= 0 or leverage <= 0:
        return False
    side = side.lower()
    if side == "long":
        threshold = entry_price * (1 - 1 / leverage + maintenance_margin_pct)
        return mark_price <= threshold
    if side == "short":
        threshold = entry_price * (1 + 1 / leverage - maintenance_margin_pct)
        return mark_price >= threshold
    return False


def apply_funding(notional: float, funding_rate: float, hours: float) -> float:
    """Funding owed in USDT over a holding period.

    Funding rate is quoted per 8 hour interval, the perp standard.
    Positive means longs pay shorts, so a long owes a positive amount.
    """
    if hours <= 0:
        return 0.0
    return notional * funding_rate * (hours / FUNDING_INTERVAL_HOURS)
