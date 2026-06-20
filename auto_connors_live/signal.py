# =============================================================================
# Connors Live — modules/signal.py
# RSI(2) Wilder, señales de entrada (RSI<10) y salida (RSI>70 o MAX_DAYS).
# =============================================================================

import json
import logging
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from config import (UNIVERSE, RSI_PERIOD, RSI_ENTRY_THRESHOLD,
                    RSI_EXIT_THRESHOLD, MAX_DAYS_HELD, MAX_POSITIONS)
import db
from modules.data import fetch_all_closes_with_current, fetch_closes_with_current

logger = logging.getLogger(__name__)


# ─── RSI WILDER (implementación exacta del backtest v3) ──────────────────────

def rsi_wilder(closes: List[float], period: int = RSI_PERIOD) -> List[Optional[float]]:
    """
    RSI Wilder período 2. Implementación idéntica al backtest validado.
    Retorna lista de misma longitud que closes, con None donde no hay datos suficientes.
    """
    n = len(closes)
    result = [None] * n
    if n < period + 1:
        return result

    avg_g = avg_l = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            avg_g += d
        else:
            avg_l -= d
    avg_g /= period
    avg_l /= period

    result[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)

    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        result[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)

    return result


def calc_rsi2(closes: List[float]) -> Optional[float]:
    """Calcula el RSI(2) actual (último valor) de una serie de cierres."""
    values = rsi_wilder(closes, RSI_PERIOD)
    # Último valor no-None
    for v in reversed(values):
        if v is not None:
            return round(v, 4)
    return None


# ─── SEÑALES DE SALIDA ────────────────────────────────────────────────────────

def evaluate_exits(today_str: str = None) -> List[Dict]:
    """
    Evalúa posiciones abiertas para señales de salida.
    Retorna lista de trades que deben cerrarse con razón.
    
    Criterios:
    1. RSI(2) > 70 → cerrar (RSI_EXIT)
    2. Días en posición >= 10 → cerrar (MAX_DAYS)
    """
    if today_str is None:
        today_str = date.today().isoformat()

    open_trades = db.get_open_trades()
    if not open_trades:
        logger.info("Sin posiciones abiertas — nada que evaluar para salida")
        return []

    exits = []
    today_date = datetime.strptime(today_str, "%Y-%m-%d").date()

    for trade in open_trades:
        ticker = trade["ticker"]
        entry_date = datetime.strptime(trade["date_entry"], "%Y-%m-%d").date()
        days_held = (today_date - entry_date).days

        # Criterio 2: MAX_DAYS (evaluar primero, no necesita datos)
        if days_held >= MAX_DAYS_HELD:
            exits.append({
                "trade": trade,
                "reason": "MAX_DAYS",
                "details": f"{ticker} días={days_held} >= {MAX_DAYS_HELD}",
            })
            logger.info(f"EXIT MAX_DAYS: {ticker} días={days_held}")
            continue

        # Criterio 1: RSI > 70
        closes = fetch_closes_with_current(ticker)
        if closes is None:
            logger.warning(f"Sin datos para evaluar salida de {ticker} — mantener")
            continue

        rsi = calc_rsi2(closes)
        if rsi is None:
            logger.warning(f"RSI no calculable para {ticker} — mantener")
            continue

        logger.info(f"Exit eval: {ticker} RSI(2)={rsi:.2f} días={days_held}")

        if rsi > RSI_EXIT_THRESHOLD:
            exits.append({
                "trade": trade,
                "reason": "RSI_EXIT",
                "details": f"{ticker} RSI(2)={rsi:.2f} > {RSI_EXIT_THRESHOLD}",
                "rsi": rsi,
            })
            logger.info(f"EXIT RSI: {ticker} RSI(2)={rsi:.2f} > {RSI_EXIT_THRESHOLD}")

    # Log señal de salidas
    if exits:
        db.save_signal({
            "date": today_str,
            "candidates": json.dumps([{
                "ticker": e["trade"]["ticker"],
                "reason": e["reason"],
                "details": e["details"],
            } for e in exits]),
            "selected": ",".join(e["trade"]["ticker"] for e in exits),
            "action": "EXIT",
            "details": json.dumps({"count": len(exits)}),
        })

    return exits


# ─── SEÑALES DE ENTRADA ──────────────────────────────────────────────────────

def evaluate_entries(today_str: str = None) -> List[Dict]:
    """
    Evalúa los 22 ETFs para señales de entrada.
    Retorna lista de candidatos ordenados por RSI más bajo, limitados a slots libres.
    
    Criterios:
    - RSI(2) < 10
    - No tener ya posición abierta en ese ETF
    - Slots libres (MAX_POSITIONS - posiciones_abiertas)
    """
    if today_str is None:
        today_str = date.today().isoformat()

    open_trades = db.get_open_trades()
    open_tickers = {t["ticker"] for t in open_trades}
    slots_free = MAX_POSITIONS - len(open_trades)

    if slots_free <= 0:
        logger.info(f"Sin slots libres ({len(open_trades)}/{MAX_POSITIONS}) — no evaluar entradas")
        db.save_signal({
            "date": today_str,
            "candidates": "[]",
            "selected": "",
            "action": "NONE",
            "details": json.dumps({"reason": "sin slots libres"}),
        })
        return []

    # Descargar cierres de todos los ETFs
    all_closes = fetch_all_closes_with_current()

    candidates = []
    all_rsi = []  # Para log completo

    for ticker in UNIVERSE:
        closes = all_closes.get(ticker)
        if not closes:
            continue

        rsi = calc_rsi2(closes)
        if rsi is None:
            continue

        all_rsi.append({"ticker": ticker, "rsi": round(rsi, 2)})

        # Filtrar: RSI < threshold y no tener posición abierta
        if rsi < RSI_ENTRY_THRESHOLD and ticker not in open_tickers:
            candidates.append({
                "ticker": ticker,
                "rsi": round(rsi, 2),
                "close": closes[-1],
            })

    # Ordenar por RSI más bajo (más sobrevendido primero)
    candidates.sort(key=lambda x: x["rsi"])

    # Limitar a slots libres
    selected = candidates[:slots_free]

    # Log
    logger.info(f"Entry eval: {len(candidates)} candidatos RSI<{RSI_ENTRY_THRESHOLD}, "
                f"{slots_free} slots libres, seleccionados: "
                f"{[s['ticker'] for s in selected] if selected else 'ninguno'}")

    db.save_signal({
        "date": today_str,
        "candidates": json.dumps(candidates),
        "selected": ",".join(s["ticker"] for s in selected),
        "action": "ENTRY" if selected else "NONE",
        "details": json.dumps({
            "all_rsi": sorted(all_rsi, key=lambda x: x["rsi"]),
            "slots_free": slots_free,
            "open_tickers": list(open_tickers),
        }),
    })

    return selected
