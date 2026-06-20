# =============================================================================
# AutoInver Live — modules/filters.py
# Filtros de mercado activables/desactivables. Cada filtro retorna (ok, reason).
# =============================================================================

import logging
import numpy as np
from datetime import date, datetime
from typing import Tuple, Dict, Optional

from config import (SPY_MA_PERIOD, FILTER_SPY_MA200, FILTER_EARNINGS,
                    FILTER_MIN_VOLUME, MIN_VOLUME_THRESHOLD)
from modules.connection import conn_manager
from modules.signal import fetch_closes

logger = logging.getLogger(__name__)

# ─── FILTRO 1: SPY por encima de MA200 ────────────────────────────────────────

def filter_spy_ma200() -> Tuple[bool, str]:
    """
    Retorna (True, "") si SPY cierra por encima de su MA200.
    Retorna (False, razón) si no.
    """
    if not FILTER_SPY_MA200:
        return True, "filtro desactivado"

    closes = fetch_closes("SPY", lookback=SPY_MA_PERIOD + 20)
    if closes is None or len(closes) < SPY_MA_PERIOD:
        return False, f"SPY: datos insuficientes ({len(closes) if closes else 0} barras)"

    ma200 = float(np.mean(closes[-SPY_MA_PERIOD:]))
    last  = closes[-1]
    above = last > ma200

    logger.info(f"SPY MA200: precio={last:.2f} MA200={ma200:.2f} "
                f"{'OK por encima' if above else 'X por debajo'}")

    if above:
        return True, f"SPY {last:.2f} > MA200 {ma200:.2f}"
    else:
        return False, f"SPY {last:.2f} < MA200 {ma200:.2f} — no operar"


# ─── FILTRO 2: Earnings ────────────────────────────────────────────────────────

# Tabla estática de earnings aproximados (actualizar trimestralmente).
# Formato: {"TICKER": ["YYYY-MM-DD", ...]}
# En producción se podría conectar a una API de earnings (e.g. Finnhub, Polygon).
EARNINGS_DATES: Dict[str, list] = {
    "AMD":  [],
    "NVDA": [],
    "META": [],
    "TSLA": [],
    "ENPH": [],
    "SMCI": [],
    "MARA": [],
}


def filter_earnings(ticker: str) -> Tuple[bool, str]:
    """
    No operar el día anterior ni el día posterior a un earnings.
    Retorna (True, "") si es seguro operar.
    """
    if not FILTER_EARNINGS:
        return True, "filtro desactivado"

    today_str = date.today().isoformat()
    dates     = EARNINGS_DATES.get(ticker, [])

    for ed in dates:
        try:
            ed_date = datetime.strptime(ed, "%Y-%m-%d").date()
            diff    = abs((date.today() - ed_date).days)
            if diff <= 1:
                return False, f"{ticker} earnings el {ed} (diff={diff}d)"
        except ValueError:
            logger.warning(f"Fecha de earnings inválida: {ed}")

    return True, "sin earnings próximos"


# ─── FILTRO 3: Volumen mínimo ──────────────────────────────────────────────────

def filter_volume(ticker: str) -> Tuple[bool, str]:
    """
    Verifica que el volumen medio (20 días) supere MIN_VOLUME_THRESHOLD.
    Previene operar en acciones con baja liquidez.
    """
    if not FILTER_MIN_VOLUME:
        return True, "filtro desactivado"

    # Usamos el servidor IBKR server existente para obtener datos
    # o directamente desde la app IB
    app = conn_manager.app
    if app is None or not app.connected:
        logger.warning(f"Sin conexión para verificar volumen de {ticker}")
        return True, "no verificado (sin conexión)"

    bars = app.get_historical_data(ticker, duration="30 D", bar_size="1 day")
    if not bars or len(bars) < 10:
        return True, "no verificado (datos insuficientes)"

    volumes = [b["volume"] for b in bars[-20:] if b["volume"] > 0]
    avg_vol = float(np.mean(volumes)) if volumes else 0

    ok = avg_vol >= MIN_VOLUME_THRESHOLD
    reason = f"{ticker} vol_avg={avg_vol:.0f} {'≥' if ok else '<'} {MIN_VOLUME_THRESHOLD:.0f}"
    logger.info(f"Filtro volumen: {reason}")

    return ok, reason


# ─── FILTRO 4: No posición abierta ────────────────────────────────────────────

def filter_no_open_position() -> Tuple[bool, str]:
    """
    Solo se opera si NO hay una posición abierta actualmente.
    AutoInver opera máximo 1 posición simultánea.
    """
    import db
    open_trade = db.get_open_trade()
    if open_trade:
        return False, f"Posición abierta en {open_trade['ticker']} desde {open_trade['date_entry']}"
    return True, "sin posición abierta"


# ─── FILTRO 5: Capital mínimo ──────────────────────────────────────────────────

def filter_min_capital() -> Tuple[bool, str]:
    """
    Verifica que haya capital suficiente para abrir una posición.
    """
    from config import MIN_TRADE_CAPITAL
    app = conn_manager.app
    if app is None or not app.connected:
        return True, "no verificado (sin conexión)"

    capital = app.account_value
    ok      = capital >= MIN_TRADE_CAPITAL
    return ok, f"capital=${capital:.2f} {'≥' if ok else '<'} min=${MIN_TRADE_CAPITAL:.2f}"


# ─── ORQUESTADOR DE FILTROS ───────────────────────────────────────────────────

def run_all_filters(ticker: str) -> Tuple[bool, str, bool]:
    """
    Ejecuta todos los filtros en secuencia.
    Retorna (filter_passed, reason_string, spy_above_ma200).

    Si cualquier filtro falla, retorna False inmediatamente.
    """
    results = []

    # 1. SPY MA200
    ok, reason = filter_spy_ma200()
    spy_above  = ok
    results.append(("SPY MA200", ok, reason))
    if not ok:
        logger.warning(f"Filtro SPY MA200 falló: {reason}")
        return False, reason, False

    # 2. Sin posición abierta
    ok, reason = filter_no_open_position()
    results.append(("Sin posición", ok, reason))
    if not ok:
        logger.warning(f"Filtro posición abierta: {reason}")
        return False, reason, spy_above

    # 3. Earnings
    ok, reason = filter_earnings(ticker)
    results.append(("Earnings", ok, reason))
    if not ok:
        logger.warning(f"Filtro earnings: {reason}")
        return False, reason, spy_above

    # 4. Volumen
    ok, reason = filter_volume(ticker)
    results.append(("Volumen", ok, reason))
    if not ok:
        logger.warning(f"Filtro volumen: {reason}")
        return False, reason, spy_above

    # 5. Capital mínimo
    ok, reason = filter_min_capital()
    results.append(("Capital", ok, reason))
    if not ok:
        logger.warning(f"Filtro capital: {reason}")
        return False, reason, spy_above

    # Todos los filtros OK
    summary = " | ".join(f"{name}: OK" for name, ok, _ in results)
    logger.info(f"Filtros OK: {summary}")
    return True, "todos los filtros OK", spy_above
