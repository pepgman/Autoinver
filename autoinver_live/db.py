# =============================================================================
# AutoInver Live — db.py
# SQLite schema, inicialización y helpers CRUD para todo el sistema.
# =============================================================================

import sqlite3
import logging
from datetime import datetime, date
from typing import Optional, List, Dict, Any
from contextlib import contextmanager

from config import DB_PATH

logger = logging.getLogger(__name__)

# ─── SCHEMA ───────────────────────────────────────────────────────────────────

SCHEMA_SQL = """
-- Señales diarias calculadas
CREATE TABLE IF NOT EXISTS signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,          -- YYYY-MM-DD
    ticker          TEXT NOT NULL,          -- acción seleccionada
    rsi_value       REAL NOT NULL,          -- RSI del ticker elegido
    rsi_ranking     TEXT,                   -- JSON con ranking completo
    spy_above_ma200 INTEGER NOT NULL,       -- 1 = sí, 0 = no
    filter_passed   INTEGER NOT NULL,       -- 1 = todos los filtros OK
    filter_reason   TEXT,                   -- razón si filter_passed=0
    entry_price     REAL,                   -- precio cierre del día D
    tp_price        REAL,                   -- precio TP calculado
    sl_price        REAL,                   -- precio SL calculado
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(date)
);

-- Órdenes enviadas a IBKR
CREATE TABLE IF NOT EXISTS orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,          -- YYYY-MM-DD del trade
    ibkr_order_id   INTEGER,               -- orderId de IBKR (parent MOC)
    ibkr_tp_id      INTEGER,               -- orderId del TP (limit)
    ibkr_sl_id      INTEGER,               -- orderId del SL (stop)
    ticker          TEXT NOT NULL,
    order_type      TEXT NOT NULL,         -- MOC | LMT | STP
    status          TEXT NOT NULL,         -- PENDING|SUBMITTED|FILLED|CANCELLED|ERROR
    shares          INTEGER,
    limit_price     REAL,
    stop_price      REAL,
    filled_price    REAL,
    filled_at       TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

-- Trades completos (entrada + salida)
CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date_entry      TEXT NOT NULL,          -- YYYY-MM-DD
    date_exit       TEXT,
    ticker          TEXT NOT NULL,
    shares          INTEGER NOT NULL,
    entry_price     REAL NOT NULL,
    exit_price      REAL,
    exit_type       TEXT,                  -- TP | SL | EOD | MANUAL
    pnl_gross       REAL,                  -- P&L bruto en USD
    pnl_pct         REAL,                  -- P&L en %
    status          TEXT NOT NULL,         -- OPEN | CLOSED
    ibkr_parent_id  INTEGER,
    notes           TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

-- Estado del sistema (clave-valor)
CREATE TABLE IF NOT EXISTS system_state (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL,
    updated_at      TEXT DEFAULT (datetime('now'))
);

-- Log de eventos importantes
CREATE TABLE IF NOT EXISTS event_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    level           TEXT NOT NULL,         -- INFO | WARNING | ERROR | TRADE
    event           TEXT NOT NULL,
    details         TEXT,
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Índices de performance
CREATE INDEX IF NOT EXISTS idx_signals_date  ON signals(date);
CREATE INDEX IF NOT EXISTS idx_orders_date   ON orders(date);
CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_date   ON trades(date_entry);
"""

# ─── CONEXIÓN ─────────────────────────────────────────────────────────────────

@contextmanager
def get_db():
    """Context manager que devuelve una conexión SQLite thread-safe."""
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row  # resultados como dicts
    conn.execute("PRAGMA journal_mode=WAL")  # escritura concurrente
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
    """Inicializar base de datos y crear tablas si no existen."""
    with get_db() as conn:
        conn.executescript(SCHEMA_SQL)
    logger.info(f"Base de datos inicializada: {DB_PATH}")


# ─── SYSTEM STATE ──────────────────────────────────────────────────────────────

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


# ─── SIGNALS ──────────────────────────────────────────────────────────────────

def save_signal(data: Dict[str, Any]) -> int:
    """Guardar señal diaria calculada. Retorna el id."""
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO signals
                (date, ticker, rsi_value, rsi_ranking, spy_above_ma200,
                 filter_passed, filter_reason, entry_price, tp_price, sl_price)
            VALUES (:date, :ticker, :rsi_value, :rsi_ranking, :spy_above_ma200,
                    :filter_passed, :filter_reason, :entry_price, :tp_price, :sl_price)
            ON CONFLICT(date) DO UPDATE SET
                ticker=excluded.ticker, rsi_value=excluded.rsi_value,
                rsi_ranking=excluded.rsi_ranking, spy_above_ma200=excluded.spy_above_ma200,
                filter_passed=excluded.filter_passed, filter_reason=excluded.filter_reason,
                entry_price=excluded.entry_price, tp_price=excluded.tp_price,
                sl_price=excluded.sl_price
        """, data)
        return cur.lastrowid


def get_signal(date_str: str = None) -> Optional[Dict]:
    """Obtener señal de un día (por defecto, hoy)."""
    if date_str is None:
        date_str = date.today().isoformat()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM signals WHERE date = ?", (date_str,)
        ).fetchone()
        return dict(row) if row else None


def get_recent_signals(n: int = 20) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM signals ORDER BY date DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]


# ─── ORDERS ───────────────────────────────────────────────────────────────────

def save_order(data: Dict[str, Any]) -> int:
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO orders
                (date, ibkr_order_id, ibkr_tp_id, ibkr_sl_id, ticker,
                 order_type, status, shares, limit_price, stop_price)
            VALUES (:date, :ibkr_order_id, :ibkr_tp_id, :ibkr_sl_id, :ticker,
                    :order_type, :status, :shares, :limit_price, :stop_price)
        """, data)
        return cur.lastrowid


def update_order_status(ibkr_order_id: int, status: str, filled_price: float = None):
    with get_db() as conn:
        conn.execute("""
            UPDATE orders
            SET status = ?, filled_price = ?,
                filled_at = CASE WHEN ? IN ('FILLED') THEN datetime('now') ELSE filled_at END,
                updated_at = datetime('now')
            WHERE ibkr_order_id = ?
        """, (status, filled_price, status, ibkr_order_id))


def get_open_orders(date_str: str = None) -> List[Dict]:
    if date_str is None:
        date_str = date.today().isoformat()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM orders
            WHERE date = ? AND status IN ('PENDING', 'SUBMITTED', 'PRESUBMITTED')
        """, (date_str,)).fetchall()
        return [dict(r) for r in rows]


# ─── TRADES ───────────────────────────────────────────────────────────────────

def open_trade(data: Dict[str, Any]) -> int:
    """Registrar apertura de un trade."""
    with get_db() as conn:
        cur = conn.execute("""
            INSERT INTO trades
                (date_entry, ticker, shares, entry_price, status, ibkr_parent_id, notes)
            VALUES (:date_entry, :ticker, :shares, :entry_price, 'OPEN', :ibkr_parent_id, :notes)
        """, data)
        return cur.lastrowid


def close_trade(trade_id: int, exit_price: float, exit_type: str):
    """Cerrar un trade y calcular P&L."""
    with get_db() as conn:
        trade = conn.execute(
            "SELECT * FROM trades WHERE id = ?", (trade_id,)
        ).fetchone()
        if not trade:
            raise ValueError(f"Trade {trade_id} no encontrado")

        pnl_gross = (exit_price - trade["entry_price"]) * trade["shares"]
        pnl_pct   = ((exit_price / trade["entry_price"]) - 1) * 100

        conn.execute("""
            UPDATE trades
            SET exit_price  = ?,
                exit_type   = ?,
                pnl_gross   = ?,
                pnl_pct     = ?,
                status      = 'CLOSED',
                date_exit   = date('now'),
                updated_at  = datetime('now')
            WHERE id = ?
        """, (exit_price, exit_type, pnl_gross, pnl_pct, trade_id))

    # Actualizar capital virtual con el P&L (fuera del context manager para evitar lock)
    update_virtual_capital(pnl_gross)

    return {"pnl_gross": pnl_gross, "pnl_pct": pnl_pct}


def get_open_trade() -> Optional[Dict]:
    """Retorna el trade actualmente abierto, si existe."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM trades WHERE status = 'OPEN' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


def get_trade_history(n: int = 50) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM trades ORDER BY date_entry DESC LIMIT ?
        """, (n,)).fetchall()
        return [dict(r) for r in rows]


def get_stats() -> Dict[str, Any]:
    """Estadísticas acumuladas para el dashboard."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT
                COUNT(*)                                    AS total_trades,
                SUM(CASE WHEN pnl_gross > 0 THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN pnl_gross <= 0 THEN 1 ELSE 0 END) AS losses,
                SUM(pnl_gross)                              AS total_pnl,
                AVG(pnl_pct)                                AS avg_pnl_pct,
                MAX(pnl_pct)                                AS best_trade_pct,
                MIN(pnl_pct)                                AS worst_trade_pct
            FROM trades
            WHERE status = 'CLOSED'
        """).fetchone()

        stats = dict(row)
        total = stats["total_trades"] or 0
        wins  = stats["wins"] or 0
        stats["win_rate"] = round((wins / total * 100), 1) if total > 0 else 0
        return stats


# ─── CAPITAL VIRTUAL (COMPOUNDING) ────────────────────────────────────────────

def get_virtual_capital() -> float:
    """Retorna el capital virtual actual. Si no existe, lo inicializa desde config."""
    val = get_state("virtual_capital")
    if val:
        return float(val)
    from config import FIXED_CAPITAL
    initial = float(FIXED_CAPITAL) if FIXED_CAPITAL > 0 else 10000.0
    set_state("virtual_capital", str(initial))
    return initial


def update_virtual_capital(pnl_gross: float):
    """Suma o resta el P&L al capital virtual."""
    current = get_virtual_capital()
    new_capital = current + pnl_gross
    set_state("virtual_capital", str(round(new_capital, 2)))
    logger.info(f"Capital virtual: ${current:.2f} + ${pnl_gross:.2f} = ${new_capital:.2f}")


# ─── EVENT LOG ────────────────────────────────────────────────────────────────

def log_event(level: str, event: str, details: str = None):
    """Guardar evento importante en la base de datos."""
    with get_db() as conn:
        conn.execute("""
            INSERT INTO event_log (level, event, details)
            VALUES (?, ?, ?)
        """, (level, event, details))


def get_recent_events(n: int = 50) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM event_log ORDER BY created_at DESC LIMIT ?
        """, (n,)).fetchall()
        return [dict(r) for r in rows]
