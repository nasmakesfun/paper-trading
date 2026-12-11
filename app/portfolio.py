"""Two virtual wallets: meme spot and futures. Paper only.

Spot (meme) positions are long only and fully cash-collateralised:
buying deducts the full notional plus fee, selling credits it back.

Futures positions use isolated margin: opening a long or a short locks
only notional / leverage plus fee as margin. Equity is cash plus
locked margin plus unrealised PnL. A short is opened with open_short
and closed with close_short; buy/sell refuse to touch a position of
the opposite side so a long is never silently flipped into a short.
"""
from __future__ import annotations

from .config import Config, Fill, Quote
from .engine import (
    apply_funding,
    check_liquidation,
    simulate_futures_fill,
    simulate_market_order,
)


class Portfolio:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.meme_cash: float = cfg.meme_wallet_usdt
        self.futures_cash: float = cfg.futures_wallet_usdt
        self.positions: dict[str, dict] = {}
        self.realised_pnl_usdt: float = 0.0

    def _cash(self, market: str) -> float:
        return self.meme_cash if market == "meme" else self.futures_cash

    def _set_cash(self, market: str, value: float) -> None:
        if market == "meme":
            self.meme_cash = value
        else:
            self.futures_cash = value

    @staticmethod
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

    def _margin(self, notional: float, leverage: float) -> float:
        return notional / leverage if leverage > 0 else notional

    def buy(
        self,
        market: str,
        quote: Quote,
        qty: float,
        leverage: float | None = None,
    ) -> Fill:
        """Buy (open/add long). Futures use isolated margin, meme is spot."""
        pos = self.positions.get(quote.symbol)
        if pos is not None and pos.get("side") == "short":
            return self._reject(
                quote, "buy", qty,
                "position is short, use close_short to buy it back",
            )
        lev = self.cfg.futures_leverage if leverage is None else leverage
        if market == "futures":
            fill = simulate_futures_fill(quote, "buy", qty, self.cfg, leverage=lev)
        else:
            fill = simulate_market_order(quote, "buy", qty, self.cfg)
        if fill.rejected:
            return fill
        if market == "futures":
            cost = self._margin(fill.notional_usdt, lev) + fill.fee_usdt
        else:
            cost = fill.notional_usdt + fill.fee_usdt
        if cost > self._cash(market):
            return self._reject(
                quote, "buy", qty, f"insufficient cash: need {cost:.2f}",
            )
        self._set_cash(market, self._cash(market) - cost)
        margin = self._margin(fill.notional_usdt, lev) if market == "futures" else 0.0
        if pos is None:
            self.positions[quote.symbol] = {
                "qty": qty,
                "avg_price": fill.fill_price,
                "side": "long",
                "leverage": lev,
                "market": market,
                "margin_locked": margin,
            }
        else:
            total_qty = pos["qty"] + qty
            pos["avg_price"] = (
                pos["avg_price"] * pos["qty"] + fill.fill_price * qty
            ) / total_qty
            pos["qty"] = total_qty
            pos["margin_locked"] = pos.get("margin_locked", 0.0) + margin
        return fill

    def sell(self, market: str, quote: Quote, qty: float) -> Fill:
        """Sell (close/reduce a long). Refuses a short position."""
        pos = self.positions.get(quote.symbol)
        if pos is None or pos["qty"] < qty:
            held = pos["qty"] if pos else 0.0
            return self._reject(
                quote, "sell", qty,
                f"insufficient position: hold {held}, tried to sell {qty}",
            )
        if pos.get("side") == "short":
            return self._reject(
                quote, "sell", qty,
                "position is short, use close_short to buy it back",
            )
        if market == "futures":
            fill = simulate_futures_fill(quote, "sell", qty, self.cfg)
        else:
            fill = simulate_market_order(quote, "sell", qty, self.cfg)
        if fill.rejected:
            return fill
        pnl = (fill.fill_price - pos["avg_price"]) * qty - fill.fee_usdt
        self.realised_pnl_usdt += pnl
        if market == "futures":
            margin_released = pos.get("margin_locked", 0.0) * (qty / pos["qty"])
            pos["margin_locked"] = pos.get("margin_locked", 0.0) - margin_released
            self._set_cash(
                market,
                self._cash(market) + margin_released + pnl,
            )
        else:
            self._set_cash(market, self._cash(market) + fill.notional_usdt - fill.fee_usdt)
        pos["qty"] -= qty
        if pos["qty"] <= 0:
            del self.positions[quote.symbol]
        return fill

    def open_short(
        self,
        market: str,
        quote: Quote,
        qty: float,
        leverage: float | None = None,
    ) -> Fill:
        """Open/add a short. Futures only, isolated margin.

        Entry is a simulated sell at the fill price. Only
        notional / leverage plus fee is locked as margin; the rest
        of the notional is never credited as cash, so equity stays
        honest (cash + locked margin + unrealised PnL).
        """
        if market != "futures":
            return self._reject(
                quote, "sell", qty, "short is only supported for futures",
            )
        pos = self.positions.get(quote.symbol)
        if pos is not None and pos.get("side") == "long":
            return self._reject(
                quote, "sell", qty,
                "position is long, sell it first before shorting",
            )
        lev = self.cfg.futures_leverage if leverage is None else leverage
        fill = simulate_futures_fill(quote, "sell", qty, self.cfg, leverage=lev)
        if fill.rejected:
            return fill
        margin = self._margin(fill.notional_usdt, lev)
        cost = margin + fill.fee_usdt
        if cost > self._cash(market):
            return self._reject(
                quote, "sell", qty, f"insufficient cash: need {cost:.2f}",
            )
        self._set_cash(market, self._cash(market) - cost)
        if pos is None:
            self.positions[quote.symbol] = {
                "qty": qty,
                "avg_price": fill.fill_price,
                "side": "short",
                "leverage": lev,
                "market": market,
                "margin_locked": margin,
            }
        else:
            total_qty = pos["qty"] + qty
            pos["avg_price"] = (
                pos["avg_price"] * pos["qty"] + fill.fill_price * qty
            ) / total_qty
            pos["qty"] = total_qty
            pos["margin_locked"] = pos.get("margin_locked", 0.0) + margin
        return fill

    def close_short(
        self,
        market: str,
        quote: Quote,
        qty: float,
        funding_rate: float = 0.0,
        hours_held: float = 0.0,
    ) -> Fill:
        """Buy back a short. Funding is applied here.

        Funding rate is quoted per 8h and positive means longs pay
        shorts, so a short *receives* funding: funding paid is
        negative for a short. PnL = (avg - fill) * qty - fee
        - funding_paid, and realised PnL includes that funding.
        """
        pos = self.positions.get(quote.symbol)
        if pos is None or pos.get("side") != "short" or pos["qty"] < qty:
            held = pos["qty"] if pos and pos.get("side") == "short" else 0.0
            return self._reject(
                quote, "buy", qty,
                f"insufficient short position: hold {held}, tried to close {qty}",
            )
        fill = simulate_futures_fill(quote, "buy", qty, self.cfg)
        if fill.rejected:
            return fill
        entry_notional = pos["avg_price"] * qty
        funding_paid = -apply_funding(entry_notional, funding_rate, hours_held)
        pnl = (pos["avg_price"] - fill.fill_price) * qty - fill.fee_usdt - funding_paid
        self.realised_pnl_usdt += pnl
        margin_released = pos.get("margin_locked", 0.0) * (qty / pos["qty"])
        pos["margin_locked"] = pos.get("margin_locked", 0.0) - margin_released
        self._set_cash(market, self._cash(market) + margin_released + pnl)
        pos["qty"] -= qty
        if pos["qty"] <= 0:
            del self.positions[quote.symbol]
        return fill

    def is_liquidated(self, symbol: str, mark_price: float) -> bool:
        """True when the position for symbol is liquidated at mark_price."""
        pos = self.positions.get(symbol)
        if pos is None or pos.get("market") != "futures":
            return False
        return check_liquidation(
            pos["avg_price"],
            mark_price,
            pos.get("side", "long"),
            pos.get("leverage", self.cfg.futures_leverage),
            self.cfg.maintenance_margin_pct,
        )

    def liquidate(self, symbol: str, mark_price: float) -> Fill | None:
        """Force-close a liquidated futures position at the mark price.

        Returns the closing Fill, or None when nothing is liquidated.
        Liquidation loses (almost) the whole locked margin: PnL is
        the mark-to-market loss at the liquidation threshold.
        """
        pos = self.positions.get(symbol)
        if pos is None or not self.is_liquidated(symbol, mark_price):
            return None
        qty = pos["qty"]
        side = pos.get("side", "long")
        avg = pos["avg_price"]
        market = pos.get("market", "futures")
        if side == "long":
            pnl = (mark_price - avg) * qty
        else:
            pnl = (avg - mark_price) * qty
        self.realised_pnl_usdt += pnl
        margin_released = max(pos.get("margin_locked", 0.0) + pnl, 0.0)
        self._set_cash(market, self._cash(market) + margin_released)
        del self.positions[symbol]
        return Fill(
            symbol=symbol,
            side="sell" if side == "long" else "buy",
            qty=qty,
            requested_price=mark_price,
            fill_price=mark_price,
            slippage_pct=0.0,
            fee_usdt=0.0,
            notional_usdt=qty * mark_price,
            rejected=False,
            reject_reason="liquidated",
        )

    def equity(self, mark_prices: dict) -> float:
        """Cash in both wallets plus positions marked at given prices.

        Spot long: qty * mark. Futures long: locked margin plus
        unrealised PnL. Short: locked margin plus unrealised PnL
        (avg - mark) * qty.
        """
        total = self.meme_cash + self.futures_cash
        for symbol, pos in self.positions.items():
            price = mark_prices.get(symbol, pos["avg_price"])
            if pos.get("market") == "futures":
                margin = pos.get("margin_locked", 0.0)
                if pos.get("side") == "short":
                    total += margin + (pos["avg_price"] - price) * pos["qty"]
                else:
                    total += margin + (price - pos["avg_price"]) * pos["qty"]
            else:
                total += pos["qty"] * price
        return total

    def to_dict(self) -> dict:
        return {
            "meme_cash": self.meme_cash,
            "futures_cash": self.futures_cash,
            "positions": {k: dict(v) for k, v in self.positions.items()},
            "realised_pnl_usdt": self.realised_pnl_usdt,
        }
