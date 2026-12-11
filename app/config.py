"""Shared config and data shapes. Single source of truth for interfaces.

PAPER ONLY. No real money, no exchange keys, no paid APIs.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Config:
    meme_wallet_usdt: float = 1000.0
    futures_wallet_usdt: float = 1000.0
    # Reject any meme order larger than this fraction of pool liquidity.
    max_order_pct_liquidity: float = 0.01
    # Microcap slippage assumption, conservative.
    microcap_slippage_pct: float = 0.07
    dex_fee_bps: float = 30.0  # 0.30% per side, Solana DEX
    cex_fee_bps: float = 10.0  # 0.10% per side, Binance futures
    max_position_pct: float = 0.20  # max 20% of wallet per position
    daily_loss_limit_usdt: float = 100.0
    futures_leverage: float = 3.0
    maintenance_margin_pct: float = 0.005  # 0.5% of notional
    db_path: str = "data/journal.db"
    binance_symbol: str = "BTCUSDT"
    coingecko_vs: str = "usd"
    # Cloudflare Worker proxy for DexScreener/GeckoTerminal, which
    # InstaBox cannot reach directly. Overridable via DATA_PROXY_URL.
    data_proxy_url: str = "https://paper-trading-data-proxy.nasstock80.workers.dev"


@dataclass
class Quote:
    """One price quote. price is mid price in USDT/USD."""
    symbol: str
    price: float
    liquidity_usdt: float = 0.0  # 0 = unknown, engine must treat as microcap
    volume_24h_usdt: float = 0.0
    source: str = "unknown"


@dataclass
class Fill:
    symbol: str
    side: str  # "buy" or "sell"
    qty: float
    requested_price: float
    fill_price: float
    slippage_pct: float
    fee_usdt: float
    notional_usdt: float
    rejected: bool = False
    reject_reason: str = ""


@dataclass
class Trade:
    id: int = 0
    market: str = ""  # "meme" or "futures"
    symbol: str = ""
    side: str = ""
    qty: float = 0.0
    entry_price: float = 0.0
    exit_price: float = 0.0
    entry_time: str = ""
    exit_time: str = ""
    pnl_usdt: float = 0.0
    fee_usdt: float = 0.0
    slippage_pct: float = 0.0
    funding_usdt: float = 0.0
    reason: str = ""
    status: str = "open"  # open | closed | rejected


@dataclass
class Rejection:
    time: str
    market: str
    symbol: str
    reason: str
    detail: str = ""


DEFAULT_CONFIG = Config()
