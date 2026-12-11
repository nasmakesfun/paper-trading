"""Two virtual wallets: meme spot and futures. Paper only.

Positions are long only. A buy opens or adds to a long, a sell closes
part or all of it and books realised PnL.
"""
from __future__ import annotations

from .config import Config, Fill, Quote
from .engine import simulate_futures_fill, simulate_market_order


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

    def buy(
        self,
        market: str,
        quote: Quote,
        qty: float,
        leverage: float | None = None,
    ) -> Fill:
        """Buy with the wallet for this market. Rejects when cash is short."""
        if market == "futures":
            fill = simulate_futures_fill(quote, "buy", qty, self.cfg, leverage=leverage)
        else:
            fill = simulate_market_order(quote, "buy", qty, self.cfg)
        if fill.rejected:
            return fill
        cost = fill.notional_usdt + fill.fee_usdt
        if cost > self._cash(market):
            return Fill(
                symbol=quote.symbol,
                side="buy",
                qty=qty,
                requested_price=quote.price,
                fill_price=quote.price,
                slippage_pct=0.0,
                fee_usdt=0.0,
                notional_usdt=0.0,
                rejected=True,
                reject_reason=f"insufficient cash: need {cost:.2f}",
            )
        self._set_cash(market, self._cash(market) - cost)
        pos = self.positions.get(quote.symbol)
        if pos is None:
            self.positions[quote.symbol] = {
                "qty": qty,
                "avg_price": fill.fill_price,
                "side": "long",
                "leverage": leverage or self.cfg.futures_leverage,
                "market": market,
            }
        else:
            total_qty = pos["qty"] + qty
            pos["avg_price"] = (
                pos["avg_price"] * pos["qty"] + fill.fill_price * qty
            ) / total_qty
            pos["qty"] = total_qty
        return fill

    def sell(self, market: str, quote: Quote, qty: float) -> Fill:
        """Sell a held long. Rejects when the position is too small."""
        pos = self.positions.get(quote.symbol)
        if pos is None or pos["qty"] < qty:
            held = pos["qty"] if pos else 0.0
            return Fill(
                symbol=quote.symbol,
                side="sell",
                qty=qty,
                requested_price=quote.price,
                fill_price=quote.price,
                slippage_pct=0.0,
                fee_usdt=0.0,
                notional_usdt=0.0,
                rejected=True,
                reject_reason=f"insufficient position: hold {held}, tried to sell {qty}",
            )
        if market == "futures":
            fill = simulate_futures_fill(quote, "sell", qty, self.cfg)
        else:
            fill = simulate_market_order(quote, "sell", qty, self.cfg)
        if fill.rejected:
            return fill
        self.realised_pnl_usdt += (fill.fill_price - pos["avg_price"]) * qty - fill.fee_usdt
        self._set_cash(market, self._cash(market) + fill.notional_usdt - fill.fee_usdt)
        pos["qty"] -= qty
        if pos["qty"] <= 0:
            del self.positions[quote.symbol]
        return fill

    def equity(self, mark_prices: dict) -> float:
        """Cash in both wallets plus positions marked at given prices."""
        total = self.meme_cash + self.futures_cash
        for symbol, pos in self.positions.items():
            price = mark_prices.get(symbol, pos["avg_price"])
            total += pos["qty"] * price
        return total

    def to_dict(self) -> dict:
        return {
            "meme_cash": self.meme_cash,
            "futures_cash": self.futures_cash,
            "positions": {k: dict(v) for k, v in self.positions.items()},
            "realised_pnl_usdt": self.realised_pnl_usdt,
        }
