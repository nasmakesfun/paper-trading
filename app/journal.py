"""SQLite journal for trades, rejections, and equity history.

The database path resolves against the repo root (the parent of this
file's folder), not the current working directory, so the journal lands
in data/ no matter where the process starts.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import Config, Rejection, Trade


def resolve_db_path(cfg: Config) -> Path:
    path = Path(cfg.db_path)
    if path.is_absolute():
        return path
    repo_root = Path(__file__).resolve().parents[1]
    return repo_root / path


def _connect(cfg: Config) -> sqlite3.Connection:
    db_path = resolve_db_path(cfg)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(cfg: Config) -> None:
    """Create journal tables if they do not exist yet."""
    with _connect(cfg) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT, symbol TEXT, side TEXT,
                qty REAL, entry_price REAL, exit_price REAL,
                entry_time TEXT, exit_time TEXT,
                pnl_usdt REAL, fee_usdt REAL, slippage_pct REAL,
                funding_usdt REAL, reason TEXT, status TEXT
            );
            CREATE TABLE IF NOT EXISTS rejections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                time TEXT, market TEXT, symbol TEXT,
                reason TEXT, detail TEXT
            );
            CREATE TABLE IF NOT EXISTS equity_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                time TEXT, market TEXT, equity_usdt REAL
            );
            """
        )


def record_trade(cfg: Config, trade: Trade) -> int:
    """Insert a trade and return its id. Also sets trade.id."""
    with _connect(cfg) as conn:
        cur = conn.execute(
            """INSERT INTO trades
               (market, symbol, side, qty, entry_price, exit_price,
                entry_time, exit_time, pnl_usdt, fee_usdt, slippage_pct,
                funding_usdt, reason, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trade.market, trade.symbol, trade.side, trade.qty,
                trade.entry_price, trade.exit_price, trade.entry_time,
                trade.exit_time, trade.pnl_usdt, trade.fee_usdt,
                trade.slippage_pct, trade.funding_usdt, trade.reason,
                trade.status,
            ),
        )
        trade.id = cur.lastrowid or 0
        return trade.id


def close_trade(
    cfg: Config,
    trade_id: int,
    exit_price: float,
    pnl: float,
    exit_time: str = "",
    fee_usdt: float | None = None,
    funding_usdt: float | None = None,
) -> bool:
    """Mark a trade closed with exit price and PnL. True when found."""
    with _connect(cfg) as conn:
        cur = conn.execute(
            """UPDATE trades SET exit_price = ?, pnl_usdt = ?,
               exit_time = ?, status = 'closed',
               fee_usdt = COALESCE(?, fee_usdt),
               funding_usdt = COALESCE(?, funding_usdt)
               WHERE id = ?""",
            (exit_price, pnl, exit_time, fee_usdt, funding_usdt, trade_id),
        )
        return cur.rowcount > 0


def record_rejection(cfg: Config, rejection: Rejection) -> int:
    """Insert a rejection and return its id."""
    with _connect(cfg) as conn:
        cur = conn.execute(
            "INSERT INTO rejections (time, market, symbol, reason, detail)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                rejection.time, rejection.market, rejection.symbol,
                rejection.reason, rejection.detail,
            ),
        )
        return cur.lastrowid or 0


def list_trades(cfg: Config, limit: int = 100) -> list[Trade]:
    """Newest trades first, up to limit."""
    with _connect(cfg) as conn:
        rows = conn.execute(
            "SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [Trade(**dict(row)) for row in rows]


def list_rejections(cfg: Config, limit: int = 100) -> list[Rejection]:
    """Newest rejections first, up to limit."""
    with _connect(cfg) as conn:
        rows = conn.execute(
            "SELECT time, market, symbol, reason, detail FROM rejections"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [Rejection(**dict(row)) for row in rows]


def append_equity(cfg: Config, time: str, equity_usdt: float, market: str = "") -> int:
    """Append one equity snapshot and return its id."""
    with _connect(cfg) as conn:
        cur = conn.execute(
            "INSERT INTO equity_history (time, market, equity_usdt)"
            " VALUES (?, ?, ?)",
            (time, market, equity_usdt),
        )
        return cur.lastrowid or 0


def get_equity_history(cfg: Config, limit: int = 1000) -> list[dict]:
    """Equity snapshots in time order, oldest first, up to limit."""
    with _connect(cfg) as conn:
        rows = conn.execute(
            "SELECT time, market, equity_usdt FROM equity_history"
            " ORDER BY id ASC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
