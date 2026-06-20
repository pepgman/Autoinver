# =============================================================================
# AutoInver Live — modules/risk.py
# Control de riesgo: límites diarios, semanales y consecutivos.
# =============================================================================

import logging
from datetime import date, timedelta
from typing import Tuple

from config import (MAX_DAILY_LOSS_PCT, MAX_WEEKLY_LOSS_PCT,
                    MAX_CONSECUTIVE_LOSSES)
import db

logger = logging.getLogger(__name__)


def get_daily_pnl_pct() -> float:
    """P&L del día de hoy en % sobre el capital inicial del día."""
    today = date.today().isoformat()
    with db.get_db() as conn:
        row = conn.execute("""
            SELECT SUM(pnl_gross) as pnl, SUM(entry_price * shares) as invested
            FROM trades
            WHERE date_entry = ? AND status = 'CLOSED'
        """, (today,)).fetchone()

    if not row or row["invested"] is None or row["invested"] == 0:
        return 0.0
    return (row["pnl"] / row["invested"]) * 100


def get_weekly_pnl_pct() -> float:
    """P&L de la semana actual en %."""
    today    = date.today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    with db.get_db() as conn:
        row = conn.execute("""
            SELECT SUM(pnl_gross) as pnl, SUM(entry_price * shares) as invested
            FROM trades
            WHERE date_entry >= ? AND status = 'CLOSED'
        """, (week_start,)).fetchone()

    if not row or row["invested"] is None or row["invested"] == 0:
        return 0.0
    return (row["pnl"] / row["invested"]) * 100


def get_consecutive_losses() -> int:
    """Número de pérdidas consecutivas más recientes."""
    with db.get_db() as conn:
        rows = conn.execute("""
            SELECT pnl_gross FROM trades
            WHERE status = 'CLOSED'
            ORDER BY date_exit DESC, id DESC
            LIMIT 20
        """).fetchall()

    count = 0
    for row in rows:
        if row["pnl_gross"] is not None and row["pnl_gross"] < 0:
            count += 1
        else:
            break
    return count


def check_risk_limits() -> Tuple[bool, str]:
    """
    Verificar todos los límites de riesgo.
    Retorna (ok, reason) — si ok=False, NO operar.
    """
    # Verificar estado guardado (por si el sistema se reinició y ya se paró)
    halted = db.get_state("risk_halted", "false")
    if halted == "true":
        reason = db.get_state("risk_halted_reason", "Límite de riesgo alcanzado")
        logger.warning(f"Sistema detenido por riesgo: {reason}")
        return False, reason

    # 1. Límite diario
    daily_pnl = get_daily_pnl_pct()
    if daily_pnl <= -MAX_DAILY_LOSS_PCT:
        reason = f"Pérdida diaria {daily_pnl:.2f}% ≤ límite -{MAX_DAILY_LOSS_PCT}%"
        _halt_trading(reason)
        return False, reason

    # 2. Límite semanal
    weekly_pnl = get_weekly_pnl_pct()
    if weekly_pnl <= -MAX_WEEKLY_LOSS_PCT:
        reason = f"Pérdida semanal {weekly_pnl:.2f}% ≤ límite -{MAX_WEEKLY_LOSS_PCT}%"
        _halt_trading(reason)
        return False, reason

    # 3. Pérdidas consecutivas (solo alerta, no para)
    consec = get_consecutive_losses()
    if consec >= MAX_CONSECUTIVE_LOSSES:
        logger.warning(f"ALERTA: {consec} perdidas consecutivas — revisar el sistema")
        db.log_event("WARNING", f"{consec} pérdidas consecutivas",
                     "Considerar pausa manual del sistema")

    logger.info(f"Risk check OK: diario={daily_pnl:.2f}% "
                f"semanal={weekly_pnl:.2f}% consecutivas={consec}")
    return True, "dentro de límites"


def _halt_trading(reason: str):
    """Detener el trading y guardar la razón."""
    logger.critical(f"TRADING DETENIDO: {reason}")
    db.set_state("risk_halted", "true")
    db.set_state("risk_halted_reason", reason)
    db.log_event("ERROR", "Trading detenido por riesgo", reason)


def reset_risk_halt():
    """Reiniciar el halt de riesgo (operación manual del usuario)."""
    db.set_state("risk_halted", "false")
    db.set_state("risk_halted_reason", "")
    db.log_event("INFO", "Risk halt reiniciado manualmente")
    logger.info("Risk halt reiniciado")


def get_risk_status() -> dict:
    """Estado completo del riesgo para el dashboard."""
    return {
        "halted":           db.get_state("risk_halted", "false") == "true",
        "halt_reason":      db.get_state("risk_halted_reason", ""),
        "daily_pnl_pct":    round(get_daily_pnl_pct(), 2),
        "weekly_pnl_pct":   round(get_weekly_pnl_pct(), 2),
        "consecutive_losses": get_consecutive_losses(),
        "limits": {
            "daily_pct":    MAX_DAILY_LOSS_PCT,
            "weekly_pct":   MAX_WEEKLY_LOSS_PCT,
            "max_consec":   MAX_CONSECUTIVE_LOSSES,
        }
    }
