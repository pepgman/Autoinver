# =============================================================================
# Connors Live — db.py
# SQLite WAL mode. Adapted for RSI(2) multi-position ETF strategy.
# =============================================================================

import sqlite3
import logging
from datetime import datetime, date
from typing import Optional, List, Dict, Any
from contextlib import contextmanager

from config import DB_PATH, INITIAL_CAPITAL

logger = logging.getLogger(__name__)

# ─── SCHEMA ───────────────────────────────────────────────────────────────────

SCHEMA_SQL = """
-- Trades: posiciones abiertas y cerradas
CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT NOT NULL,
    date_entry      TEXT NOT NULL,          -- YYYY-MM-DD
    entry_price     REAL NOT NULL,
    shares          INTEGER NOT NULL,
    allocated       REAL NOT NULL,          -- capital asignado a esta posición
    date_exit       TEXT,
    exit_price      REAL,
    exit_reason     TEXT,                   -- RSI_EXIT | MAX_DAYS | MANUAL
    days_held       INTEGER,
    pnl_gross       REAL,                   -- P&L en USD
    pnl_pct         REAL,                   -- P&L en %
    status          TEXT NOT NULL DEFAULT 'OPEN',  -- OPEN | CLOSED
    ibkr_order_id   INTEGER,
    ibkr_exit_order_id INTEGER,
    notes           TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

-- Señales diarias (log de candidatos y decisiones)
CREATE TABLE IF NOT EXISTS signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,
    candidates      TEXT,                   -- JSON [{ticker, rsi}, ...]
    selected        TEXT,                   -- tickers seleccionados (comma-sep)
    action          TEXT,                   -- ENTRY | EXIT | NONE
    details         TEXT,                   -- JSON con detalles adicionales
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Capital virtual tracking
CREATE TABLE IF NOT EXISTS capital (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,
    capital         REAL NOT NULL,
    event           TEXT NOT NULL,          -- INIT | TRADE_CLOSE | ADJUSTMENT
    pnl             REAL DEFAULT 0,
    details         TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Estado del sistema (clave-valor)
CREATE TABLE IF NOT EXISTS system_state (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL,
    updated_at      TEXT DEFAULT (datetime('now'))
);

-- Log de eventos
CREATE TABLE IF NOT EXISTS event_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    level           TEXT NOT NULL,
    event           TEXT NOT NULL,
    details         TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Índices
CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_date   ON trades(date_entry);
CREATE INDEX IF NOT EXISTS idx_signals_date  ON signals(date);
CREATE INDEX IF NOT EXISTS idx_capital_date  ON capital(date);
"""

# ─── CONEXIÓN ─────────────────────────────────────────────────────────────────

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"DB error: {e}")
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(SCHEMA_SQL)
    # Inicializar capital si no existe
    if get_virtual_capital() is None:
        _set_initial_capital()
    logger.info(f"Base de datos inicializada: {DB_PATH}")


# ─── SYSTEM STATE ─────────────────────────────────────────────────────────────

def set_state(key: str, value: str):
    with get_db() as conn:
        conn.execute("""
            INSERT INTO system_state(key, value, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
        """, (key, value))


def get_state(key: str, default: str = None) -> Optional[str]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM system_state WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default


# ─── CAPITAL VIRTUAL ──────────────────────────────────────────────────────────

def _set_initial_capital():
    set_state("virtual_capital", str(INITIAL_CAPITAL))
    with get_db() as conn:
        conn.execute("""
            INSERT INTO capital (date, capital, event, details)
            VALUES (?, ?, 'INIT', 'Capital inicial')
        """, (date.today().isoformat(), INITIAL_CAPITAL))
    logger.info(f"Capital inicial establecido: ${INITIAL_CAPITAL}")


def get_virtual_capital() -> Optional[float]:
    val = get_state("virtual_capital")
    return float(val) if val else None


def update_virtual_capital(pnl_gross: float):
    current = get_virtual_capital()
    new_capital = current + pnl_gross
    set_state("virtual_capital", str(round(new_capital, 2)))
    with get_db() as conn:
        conn.execute("""
            INSERT INTO capital (date, capital, event, pnl, details)
            VALUES (?, ?, 'TRADE_CLOSE', ?, ?)
        """, (date.today().isoformat(), round(new_capital, 2),
              round(pnl_gross, 2), f"PnL: ${pnl_gross:.2f}"))
    logger.info(f"Capital: ${current:.2f} + ${pnl_gross:.2f} = ${new_capital:.2f}")


# ─── TRADES ───────────────────────────────────────────────────────────────────

def open_trade(data: Dict[str, Any]) -> int:
    """Registrar apertura de trade. data keys: ticker, date_entry, entry_price, shares, allocated, ibkr_order_id, notes"""
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO trades (ticker, date_entry, entry_price, shares, allocated,
                                ibkr_order_id, notes, status)
            VALUES (:ticker, :date_entry, :entry_price, :shares, :allocated,
                    :ibkr_order_id, :notes, 'OPEN')
        """, data)
        return cur.lastrowid


def close_trade(trade_id: int, exit_price: float, exit_reason: str,
                exit_date: str = None):
    """Cerrar trade y calcular P&L."""
    with get_db() as conn:
        trade = conn.execute(
            "SELECT * FROM trades WHERE id = ?", (trade_id,)
        ).fetchone()
        if not trade:
            raise ValueError(f"Trade {trade_id} no encontrado")

        pnl_gross = (exit_price - trade["entry_price"]) * trade["shares"]
        pnl_pct = ((exit_price / trade["entry_price"]) - 1) * 100
        entry_date = datetime.strptime(trade["date_entry"], "%Y-%m-%d").date()
        exit_dt = datetime.strptime(exit_date, "%Y-%m-%d").date() if exit_date else date.today()
        days_held = (exit_dt - entry_date).days

        conn.execute("""
            UPDATE trades
            SET exit_price = ?, exit_reason = ?, pnl_gross = ?, pnl_pct = ?,
                days_held = ?, status = 'CLOSED',
                date_exit = ?, updated_at = datetime('now')
            WHERE id = ?
        """, (exit_price, exit_reason, round(pnl_gross, 2), round(pnl_pct, 4),
              days_held, exit_dt.isoformat(), trade_id))

    update_virtual_capital(pnl_gross)
    return {"pnl_gross": round(pnl_gross, 2), "pnl_pct": round(pnl_pct, 4)}


def get_open_trades() -> List[Dict]:
    """Retorna TODAS las posiciones abiertas (hasta MAX_POSITIONS=2)."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM trades WHERE status = 'OPEN' ORDER BY date_entry ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_trade_by_ticker(ticker: str) -> Optional[Dict]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM trades WHERE status = 'OPEN' AND ticker = ?", (ticker,)
        ).fetchone()
        return dict(row) if row else None


def get_trade_history(n: int = 100) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM trades ORDER BY date_entry DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_stats() -> Dict[str, Any]:
    with get_db() as conn:
        row = conn.execute("""
            SELECT
                COUNT(*) AS total_trades,
                SUM(CASE WHEN pnl_gross > 0 THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN pnl_gross <= 0 THEN 1 ELSE 0 END) AS losses,
                SUM(pnl_gross) AS total_pnl,
                AVG(pnl_pct) AS avg_pnl_pct,
                MAX(pnl_pct) AS best_trade_pct,
                MIN(pnl_pct) AS worst_trade_pct,
                AVG(days_held) AS avg_days_held
            FROM trades WHERE status = 'CLOSED'
        """).fetchone()
        stats = dict(row)
        total = stats["total_trades"] or 0
        wins = stats["wins"] or 0
        stats["win_rate"] = round((wins / total * 100), 1) if total > 0 else 0
        stats["total_pnl"] = round(stats["total_pnl"] or 0, 2)
        return stats


# ─── SIGNALS ──────────────────────────────────────────────────────────────────

def save_signal(data: Dict[str, Any]) -> int:
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO signals (date, candidates, selected, action, details)
            VALUES (:date, :candidates, :selected, :action, :details)
        """, data)
        return cur.lastrowid


def get_recent_signals(n: int = 20) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM signals ORDER BY date DESC, id DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]


# ─── EVENT LOG ────────────────────────────────────────────────────────────────

def log_event(level: str, event: str, details: str = None):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO event_log (level, event, details) VALUES (?, ?, ?)",
            (level, event, details)
        )


def get_recent_events(n: int = 50) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM event_log ORDER BY created_at DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]


# ─── CAPITAL HISTORY ──────────────────────────────────────────────────────────

def get_capital_history() -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM capital ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
