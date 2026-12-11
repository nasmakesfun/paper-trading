"""Risk limits, kill switch, and a simple meme rug filter."""
from __future__ import annotations

from .config import Config

LOW_LIQUIDITY_USDT = 10000.0


class RiskManager:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.kill_switch: bool = False
        self.kill_reason: str = ""
        self.daily_pnl_usdt: float = 0.0

    def check_order(
        self, market: str, notional: float, wallet_equity: float
    ) -> tuple[bool, str]:
        """Allow an order only if limits pass. Returns (allowed, reason)."""
        if self.kill_switch:
            return False, f"kill switch tripped: {self.kill_reason}"
        if notional <= 0:
            return False, "notional must be positive"
        if wallet_equity <= 0:
            return False, "wallet equity must be positive"
        max_notional = self.cfg.max_position_pct * wallet_equity
        if notional > max_notional:
            return False, (
                f"notional {notional:.2f} exceeds max position "
                f"{self.cfg.max_position_pct:.0%} of equity ({max_notional:.2f})"
            )
        if self.daily_pnl_usdt <= -self.cfg.daily_loss_limit_usdt:
            return False, (
                f"daily loss limit reached: {self.daily_pnl_usdt:.2f} "
                f"vs limit {self.cfg.daily_loss_limit_usdt:.2f}"
            )
        return True, ""

    def trip(self, reason: str) -> None:
        self.kill_switch = True
        self.kill_reason = reason

    def reset(self) -> None:
        self.kill_switch = False
        self.kill_reason = ""

    def record_daily_pnl(self, pnl: float) -> None:
        """Add a day PnL. Trips the kill switch at the daily loss limit."""
        self.daily_pnl_usdt += pnl
        if self.daily_pnl_usdt <= -self.cfg.daily_loss_limit_usdt:
            self.trip(
                f"daily loss limit reached: {self.daily_pnl_usdt:.2f}"
            )


def risk_score_meme(
    liquidity: float, volume_24h: float, holders: int | None = None
) -> tuple[int, list[str]]:
    """Score rug risk 0 to 100. Higher is riskier. Returns (score, reasons)."""
    score = 0
    reasons: list[str] = []
    if liquidity < LOW_LIQUIDITY_USDT:
        score += 40
        reasons.append(f"low liquidity: {liquidity:.2f} USDT")
        if liquidity < 1000:
            score += 20
            reasons.append("liquidity under 1000 USDT")
    if liquidity > 0:
        ratio = volume_24h / liquidity
        if ratio > 10:
            score += 20
            reasons.append(f"volume/liquidity extreme: {ratio:.1f}x")
        elif ratio < 0.01:
            score += 10
            reasons.append(f"almost no volume vs liquidity: {ratio:.3f}x")
    elif volume_24h > 0:
        score += 10
        reasons.append("volume reported but liquidity unknown")
    if holders is not None and holders < 100:
        score += 20
        reasons.append(f"few holders: {holders}")
    return min(score, 100), reasons
