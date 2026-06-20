# =============================================================================
# AutoInver Live — scheduler.py
# Jobs diarios con bucle while-sleep (mismo patrón que autoinver_ibkr_server).
# Zona horaria: US/Eastern (mercado NYSE/NASDAQ).
# =============================================================================

import logging
import time
import datetime
import threading
from datetime import date

import pytz

from config import (SIGNAL_TIME_ET, ORDER_TIME_ET,
                    CHECK_FILL_ET, EOD_CLOSE_ET, PAPER_MODE)
import db
from modules.connection import conn_manager
from modules.signal import compute_and_save_signal
from modules.filters import run_all_filters
from modules.execution import (place_bracket_moc, calc_shares,
                                 cancel_bracket, close_position_market,
                                 reconcile_on_startup, check_parent_fill)
from modules.risk import check_risk_limits, get_risk_status

logger = logging.getLogger(__name__)
ET = pytz.timezone("US/Eastern")


# ─── JOB 1: 15:50 ET — Calcular señal ────────────────────────────────────────

def job_calculate_signal():
    """
    15:50 ET: Descargar datos, calcular score v1.4, verificar filtros.
    No envía órdenes todavía — solo prepara la señal.
    """
    logger.info("=== JOB 15:50 | Calculando señal ===")
    db.log_event("INFO", "Job 15:50 iniciado", "Calculando señal diaria")

    if not conn_manager.is_connected:
        logger.error("Sin conexión TWS — no se puede calcular señal")
        db.log_event("ERROR", "Job 15:50 abortado", "Sin conexión TWS")
        return

    # 1. Calcular score ranking primero (necesitamos el ticker para los filtros)
    signal = compute_and_save_signal(
        filter_passed=True,    # provisional — se actualiza abajo
        spy_above_ma200=True
    )

    if signal is None:
        db.log_event("ERROR", "Señal no calculada", "compute_and_save_signal retornó None")
        return

    ticker = signal["selected"]

    # 2. Ejecutar todos los filtros con el ticker seleccionado
    passed, reason, spy_above = run_all_filters(ticker)

    # 3. Actualizar señal con resultado real de filtros
    import json
    signal_data = {
        "date":            date.today().isoformat(),
        "ticker":          ticker,
        "rsi_value":       signal["selected_rsi"],
        "rsi_ranking":     json.dumps(signal["ranking"]),
        "spy_above_ma200": 1 if spy_above else 0,
        "filter_passed":   1 if passed else 0,
        "filter_reason":   reason,
        "entry_price":     signal["current_price"],
        "tp_price":        signal["tp_price"],
        "sl_price":        signal["sl_price"],
    }
    db.save_signal(signal_data)

    # 4. Risk check
    risk_ok, risk_reason = check_risk_limits()
    if not risk_ok:
        db.log_event("WARNING", "Risk limit: no operar", risk_reason)
        db.save_signal({**signal_data,
                        "filter_passed": 0,
                        "filter_reason": f"RIESGO: {risk_reason}"})
        return

    status = "OPERAR" if passed else f"NO OPERAR: {reason}"
    score_str = f"Score={signal.get('selected_score', 0):.4f} " if 'selected_score' in signal else ""
    logger.info(f"Señal: {ticker} {score_str}RSI={signal['selected_rsi']:.2f} -> {status}")
    db.log_event("INFO", f"Señal calculada: {ticker}",
                 f"{score_str}RSI={signal['selected_rsi']:.2f} | {status}")


# ─── JOB 2: 15:55 ET — Enviar orden ──────────────────────────────────────────

def job_place_order():
    """
    15:55 ET: Si la señal es válida, enviar orden bracket MOC a IBKR.
    """
    logger.info("=== JOB 15:55 | Enviando orden ===")

    today  = date.today().isoformat()
    signal = db.get_signal(today)

    if signal is None:
        logger.warning("Sin señal calculada para hoy — no se envía orden")
        return

    if not signal["filter_passed"]:
        logger.info(f"Filtro no pasado ({signal['filter_reason']}) — no se opera")
        return

    # Verificar conexión
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error("Sin conexión TWS — no se puede enviar orden")
        db.log_event("ERROR", "Job 15:55 abortado", "Sin conexión TWS")
        return

    ticker    = signal["ticker"]
    tp_price  = signal["tp_price"]
    sl_price  = signal["sl_price"]
    price_ref = signal["entry_price"]   # precio del cierre de ayer (referencia)

    # Calcular shares según capital virtual (compounding desde FIXED_CAPITAL)
    capital = db.get_virtual_capital()
    if capital <= 0:
        logger.error(f"Capital virtual agotado: ${capital:.2f}")
        db.log_event("ERROR", "Capital virtual agotado", f"virtual_capital={capital}")
        return

    shares = calc_shares(capital, price_ref)
    if shares <= 0:
        logger.error(f"No hay shares calculables: capital={capital} precio={price_ref}")
        return

    logger.info(f"Enviando bracket MOC: {ticker} x{shares} "
                f"TP={tp_price:.4f} SL={sl_price:.4f} capital={capital:.2f}")

    result = place_bracket_moc(ticker, shares, tp_price, sl_price)

    if result:
        db.set_state("today_parent_id", str(result["parent_id"]))
        db.set_state("today_tp_id",     str(result["tp_id"]))
        db.set_state("today_sl_id",     str(result["sl_id"]))
        db.set_state("today_ticker",    ticker)
        db.set_state("today_shares",    str(shares))
        db.log_event("TRADE", f"Orden enviada: {ticker}", str(result))
    else:
        db.log_event("ERROR", f"Error enviando orden: {ticker}")


# ─── JOB 3: 16:05 ET — Verificar ejecución MOC ───────────────────────────────

def job_check_fill():
    """
    16:05 ET: Verificar si la MOC fue ejecutada.
    Si sí → registrar apertura del trade.
    Si no → cancelar bracket y loguear.
    """
    logger.info("=== JOB 16:05 | Verificando ejecución ===")

    parent_id_str = db.get_state("today_parent_id")
    if not parent_id_str:
        logger.info("Sin orden enviada hoy — nada que verificar")
        return

    parent_id = int(parent_id_str)
    tp_id     = int(db.get_state("today_tp_id", "0"))
    sl_id     = int(db.get_state("today_sl_id", "0"))
    ticker    = db.get_state("today_ticker", "")
    shares    = int(db.get_state("today_shares", "0"))

    app = conn_manager.app
    if app is None:
        logger.error("Sin conexión para verificar ejecución")
        return

    fill_price = check_parent_fill(parent_id, timeout=60)

    if fill_price and fill_price > 0:
        # Orden ejecutada → abrir trade en BD
        trade_id = db.open_trade({
            "date_entry":      date.today().isoformat(),
            "ticker":          ticker,
            "shares":          shares,
            "entry_price":     fill_price,
            "ibkr_parent_id":  parent_id,
            "notes":           f"MOC ejecutada @{fill_price:.4f} bracket parent={parent_id}",
        })

        # Recalcular TP/SL reales sobre precio de ejecución
        from config import TAKE_PROFIT_PCT, STOP_LOSS_PCT
        real_tp = round(fill_price * (1 + TAKE_PROFIT_PCT / 100), 2)
        real_sl = round(fill_price * (1 - STOP_LOSS_PCT / 100), 2)

        db.set_state("today_trade_id",  str(trade_id))
        db.set_state("today_fill_price", str(fill_price))
        db.set_state("today_real_tp",    str(real_tp))
        db.set_state("today_real_sl",    str(real_sl))

        logger.info(f"Trade abierto: {ticker} x{shares} @{fill_price:.4f} "
                    f"TP={real_tp:.4f} SL={real_sl:.4f} trade_id={trade_id}")
        db.log_event("TRADE", f"Trade abierto: {ticker}",
                     f"shares={shares} entry={fill_price:.4f} "
                     f"TP={real_tp:.4f} SL={real_sl:.4f}")

    else:
        # MOC no ejecutada → cancelar bracket
        logger.warning(f"MOC no ejecutada para {ticker} — cancelando bracket")
        if tp_id and sl_id:
            cancel_bracket(parent_id, tp_id, sl_id)
        _clear_today_state()


# ─── JOB 4: 09:35 ET — Actualizar estado del bracket D+1 ─────────────────────

def job_morning_check():
    """
    09:35 ET del día siguiente: Verificar si el bracket está activo.
    Actualiza estado de órdenes en BD.
    """
    logger.info("=== JOB 09:35 | Morning check bracket ===")

    trade_id_str = db.get_state("today_trade_id")
    if not trade_id_str:
        logger.info("Sin trade abierto — nada que verificar")
        return

    trade   = db.get_open_trade()
    if not trade:
        logger.info("Sin trade abierto en BD")
        return

    ticker  = trade["ticker"]
    app     = conn_manager.app
    if app is None:
        return

    position = app.positions.get(ticker, {})
    logger.info(f"Posición abierta en {ticker}: {position}")
    db.log_event("INFO", f"Morning check: {ticker}", str(position))


# ─── JOB 5: 15:55 ET — Cierre forzado si bracket no ejecutado ────────────────

def job_eod_close():
    """
    15:55 ET del día D+1: Si el bracket sigue abierto, cerrar con MOC SELL.
    La MOC se ejecutará al cierre oficial de 16:00 ET.
    """
    logger.info("=== JOB 15:55 D+1 | EOD close ===")

    trade = db.get_open_trade()
    if not trade:
        logger.info("Sin trade abierto — nada que cerrar")
        return

    ticker  = trade["ticker"]
    shares  = trade["shares"]
    app     = conn_manager.app

    if app is None or not app.connected:
        logger.error(f"Sin conexión para cierre EOD de {ticker}")
        return

    # Verificar si el bracket ya se ejecutó (posición cerrada por TP o SL)
    position = app.positions.get(ticker, {})
    if not position:
        # El bracket se ejecutó durante el día — la posición ya está cerrada
        # Necesitamos actualizar el trade en BD con el precio de exit
        _resolve_bracket_exit(trade)
        return

    # La posición sigue abierta → cierre forzado con MOC
    logger.warning(f"Bracket no ejecutado — cerrando {ticker} x{shares} con MOC SELL")
    success = close_position_market(ticker, shares)

    if success:
        # Obtener precio actual como aproximación del exit
        current_price = position.get("marketPrice", trade["entry_price"])
        db.close_trade(trade["id"], current_price, "EOD")
        _clear_today_state()
        db.log_event("TRADE", f"EOD close: {ticker}",
                     f"exit_price~={current_price:.4f}")


def _resolve_bracket_exit(trade: dict):
    """
    El bracket se ejecutó (TP o SL) pero necesitamos determinar cuál
    y cerrar el trade en BD.
    """
    ticker    = trade["ticker"]
    tp_id_str = db.get_state("today_tp_id", "0")
    sl_id_str = db.get_state("today_sl_id", "0")
    tp_id = int(tp_id_str) if tp_id_str else 0
    sl_id = int(sl_id_str) if sl_id_str else 0

    app = conn_manager.app
    if not app:
        return

    tp_status = app.order_statuses.get(tp_id, {})
    sl_status = app.order_statuses.get(sl_id, {})

    if tp_status.get("status") == "Filled":
        exit_price = tp_status.get("avgFillPrice", trade["entry_price"])
        exit_type  = "TP"
    elif sl_status.get("status") == "Filled":
        exit_price = sl_status.get("avgFillPrice", trade["entry_price"])
        exit_type  = "SL"
    else:
        # Estado desconocido — usar precio de referencia
        exit_price = trade["entry_price"]
        exit_type  = "UNKNOWN"

    result = db.close_trade(trade["id"], exit_price, exit_type)
    _clear_today_state()
    logger.info(f"Trade cerrado por {exit_type}: {ticker} "
                f"exit={exit_price:.4f} PnL={result['pnl_gross']:.2f}")
    db.log_event("TRADE", f"Trade cerrado: {ticker} via {exit_type}",
                 f"exit={exit_price:.4f} PnL={result['pnl_gross']:.2f} ({result['pnl_pct']:.2f}%)")


def _clear_today_state():
    """Limpiar estado del día de la BD."""
    for key in ["today_parent_id", "today_tp_id", "today_sl_id",
                "today_ticker", "today_shares", "today_trade_id",
                "today_fill_price", "today_real_tp", "today_real_sl"]:
        db.set_state(key, "")


# ─── SCHEDULER (while-sleep) ─────────────────────────────────────────────────

def _parse_time(t: str):
    """Parsear 'HH:MM' a (hora, minuto)."""
    h, m = t.split(":")
    return int(h), int(m)


# Definir los jobs con su hora ET y función
JOBS = []

def _build_jobs():
    """Construir la lista de jobs desde config."""
    global JOBS
    sh, sm = _parse_time(SIGNAL_TIME_ET)
    oh, om = _parse_time(ORDER_TIME_ET)
    ch, cm = _parse_time(CHECK_FILL_ET)
    eh, em = _parse_time(EOD_CLOSE_ET)

    JOBS = [
        {"id": "signal",     "hour": sh, "min": sm, "fn": job_calculate_signal, "name": "Calcular señal"},
        {"id": "order",      "hour": oh, "min": om, "fn": job_place_order,      "name": "Enviar orden"},
        {"id": "fill_check", "hour": ch, "min": cm, "fn": job_check_fill,       "name": "Verificar ejecución"},
        {"id": "morning",    "hour": 9,  "min": 35, "fn": job_morning_check,    "name": "Morning check"},
        {"id": "eod_close",  "hour": eh, "min": em, "fn": job_eod_close,        "name": "EOD close"},
    ]


def run_scheduler_loop():
    """
    Bucle principal del scheduler.
    Comprueba cada 15 segundos si hay un job que ejecutar.
    Mismo patrón que autoinver_ibkr_server.py (probado y funcionando).
    """
    _build_jobs()
    last_run = {}  # {job_id: date} para no ejecutar dos veces el mismo día

    logger.info(f"Scheduler loop iniciado — {len(JOBS)} jobs programados (US/Eastern)")
    for j in JOBS:
        logger.info(f"  {j['hour']:02d}:{j['min']:02d} ET — {j['name']}")

    while True:
        now_et = datetime.datetime.now(ET)
        today = now_et.date()

        # Solo días laborables (lun=0 a vie=4)
        if now_et.weekday() < 5:
            for job in JOBS:
                if (now_et.hour == job["hour"]
                        and now_et.minute == job["min"]
                        and last_run.get(job["id"]) != today):
                    last_run[job["id"]] = today
                    logger.info(f"[SCHEDULER] Disparando: {job['name']} ({job['hour']:02d}:{job['min']:02d} ET)")
                    try:
                        job["fn"]()
                    except Exception as e:
                        logger.error(f"[SCHEDULER] Error en {job['name']}: {e}")
                        db.log_event("ERROR", f"Error en job {job['id']}", str(e))

        time.sleep(15)


# ─── ARRANQUE ─────────────────────────────────────────────────────────────────

def start_scheduler():
    """Inicializar BD, conectar TWS, reconciliar y arrancar scheduler loop."""
    logger.info("=" * 60)
    logger.info(f"AutoInver Live arrancando — PAPER_MODE={PAPER_MODE}")
    logger.info("=" * 60)

    # Inicializar BD
    db.init_db()

    # Conectar TWS
    app = conn_manager.connect()
    if app is None:
        logger.critical("No se pudo conectar a TWS — abortando")
        return None

    # Esperar a que la cuenta cargue
    time.sleep(3)

    # Reconciliar estado
    reconcile_on_startup()

    # Arrancar scheduler loop en hilo separado
    sched_thread = threading.Thread(
        target=run_scheduler_loop,
        name="SchedulerLoop",
        daemon=True
    )
    sched_thread.start()

    mode_label = "PAPER" if PAPER_MODE else "REAL"
    logger.info(f"Scheduler iniciado {mode_label}")

    db.log_event("INFO", "AutoInver Live iniciado", f"PAPER={PAPER_MODE}")

    return sched_thread


if __name__ == "__main__":
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s — %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)]
    )
    start_scheduler()
    try:
        while True:
            time.sleep(30)
    except KeyboardInterrupt:
        logger.info("Scheduler detenido")
        conn_manager.disconnect()
