# =============================================================================
# Connors Live — scheduler.py
# While-sleep loop. Evalúa salidas (15:45), entradas (15:50), fills (16:05).
# =============================================================================

import logging
import time
import datetime
import threading
import json
from datetime import date

import pytz

from config import (EXIT_EVAL_TIME_ET, ENTRY_EVAL_TIME_ET,
                    CHECK_FILL_ET, MORNING_CHECK_ET, PAPER_MODE)
import db
from modules.connection import conn_manager
from modules.signal import evaluate_exits, evaluate_entries
from modules.execution import (place_entry_order, place_exit_order,
                                check_fill, reconcile_on_startup)

logger = logging.getLogger(__name__)
ET = pytz.timezone("US/Eastern")


# ─── JOB: 15:45 ET — Evaluar salidas ─────────────────────────────────────────

def job_evaluate_exits():
    """
    15:45 ET: Para cada posición abierta, evaluar RSI(2) > 70 o MAX_DAYS >= 10.
    Enviar MOC SELL si procede.
    """
    logger.info("=== JOB 15:45 | Evaluando salidas ===")

    if not conn_manager.is_connected:
        logger.error("Sin conexión TWS — no se pueden evaluar salidas")
        db.log_event("ERROR", "Job salidas abortado", "Sin conexión TWS")
        return

    exits = evaluate_exits()

    for exit_info in exits:
        trade = exit_info["trade"]
        reason = exit_info["reason"]
        ticker = trade["ticker"]
        shares = trade["shares"]

        result = place_exit_order(ticker, shares)
        if result:
            # Guardar order_id para verificar fill después
            db.set_state(f"exit_order_{ticker}", json.dumps({
                "order_id": result["order_id"],
                "trade_id": trade["id"],
                "reason": reason,
            }))
            logger.info(f"MOC SELL enviada: {ticker} x{shares} reason={reason}")
        else:
            db.log_event("ERROR", f"Error enviando MOC SELL {ticker}", reason)

    if not exits:
        logger.info("Sin salidas necesarias")


# ─── JOB: 15:50 ET — Evaluar entradas ────────────────────────────────────────

def job_evaluate_entries():
    """
    15:50 ET: Calcular RSI(2) de los 22 ETFs.
    Si RSI < 10 y hay slots libres → MOC BUY.
    """
    logger.info("=== JOB 15:50 | Evaluando entradas ===")

    if not conn_manager.is_connected:
        logger.error("Sin conexión TWS — no se pueden evaluar entradas")
        db.log_event("ERROR", "Job entradas abortado", "Sin conexión TWS")
        return

    candidates = evaluate_entries()

    for candidate in candidates:
        ticker = candidate["ticker"]
        price = candidate["close"]

        result = place_entry_order(ticker, price)
        if result:
            db.set_state(f"entry_order_{ticker}", json.dumps({
                "order_id": result["order_id"],
                "shares": result["shares"],
                "price_ref": price,
                "allocated": result["allocated"],
            }))
            logger.info(f"MOC BUY enviada: {ticker} x{result['shares']} RSI={candidate['rsi']:.2f}")
        else:
            db.log_event("ERROR", f"Error enviando MOC BUY {ticker}",
                         f"RSI={candidate['rsi']:.2f}")

    if not candidates:
        logger.info("Sin candidatos de entrada")


# ─── JOB: 16:05 ET — Verificar fills ─────────────────────────────────────────

def job_check_fills():
    """
    16:05 ET: Verificar ejecución de MOCs enviadas.
    - Entry fills → abrir trade en BD
    - Exit fills → cerrar trade en BD
    """
    logger.info("=== JOB 16:05 | Verificando fills ===")

    today_str = date.today().isoformat()

    # 1. Verificar fills de salida
    open_trades = db.get_open_trades()
    for trade in open_trades:
        ticker = trade["ticker"]
        exit_data = db.get_state(f"exit_order_{ticker}")
        if not exit_data:
            continue

        info = json.loads(exit_data)
        fill_price = check_fill(info["order_id"], timeout=60)

        if fill_price and fill_price > 0:
            result = db.close_trade(
                trade_id=info["trade_id"],
                exit_price=fill_price,
                exit_reason=info["reason"],
                exit_date=today_str,
            )
            logger.info(f"Trade cerrado: {ticker} @{fill_price:.4f} "
                        f"reason={info['reason']} PnL=${result['pnl_gross']:.2f}")
            db.log_event("TRADE", f"Trade cerrado: {ticker}",
                         f"exit={fill_price:.4f} reason={info['reason']} "
                         f"PnL=${result['pnl_gross']:.2f} ({result['pnl_pct']:.2f}%)")
        else:
            logger.warning(f"Exit MOC no ejecutada para {ticker}")
            db.log_event("WARNING", f"Exit MOC no ejecutada: {ticker}",
                         f"orderId={info['order_id']}")

        db.set_state(f"exit_order_{ticker}", "")

    # 2. Verificar fills de entrada
    from config import UNIVERSE
    for ticker in UNIVERSE:
        entry_data = db.get_state(f"entry_order_{ticker}")
        if not entry_data:
            continue

        info = json.loads(entry_data)
        fill_price = check_fill(info["order_id"], timeout=60)

        if fill_price and fill_price > 0:
            trade_id = db.open_trade({
                "ticker": ticker,
                "date_entry": today_str,
                "entry_price": fill_price,
                "shares": info["shares"],
                "allocated": info["allocated"],
                "ibkr_order_id": info["order_id"],
                "notes": f"MOC BUY @{fill_price:.4f} ref={info['price_ref']:.2f}",
            })
            logger.info(f"Trade abierto: {ticker} x{info['shares']} @{fill_price:.4f} "
                        f"trade_id={trade_id}")
            db.log_event("TRADE", f"Trade abierto: {ticker}",
                         f"shares={info['shares']} entry={fill_price:.4f}")
        else:
            logger.warning(f"Entry MOC no ejecutada para {ticker}")
            db.log_event("WARNING", f"Entry MOC no ejecutada: {ticker}",
                         f"orderId={info['order_id']}")

        db.set_state(f"entry_order_{ticker}", "")


# ─── JOB: 09:35 ET — Morning reconciliation ──────────────────────────────────

def job_morning_check():
    """09:35 ET: Verificar estado de posiciones vs IBKR."""
    logger.info("=== JOB 09:35 | Morning check ===")
    reconcile_on_startup()


# ─── SCHEDULER LOOP ──────────────────────────────────────────────────────────

def _parse_time(t: str):
    h, m = t.split(":")
    return int(h), int(m)


JOBS = []

def _build_jobs():
    global JOBS
    exh, exm = _parse_time(EXIT_EVAL_TIME_ET)
    enh, enm = _parse_time(ENTRY_EVAL_TIME_ET)
    ch, cm = _parse_time(CHECK_FILL_ET)
    mh, mm = _parse_time(MORNING_CHECK_ET)

    JOBS = [
        {"id": "exits",     "hour": exh, "min": exm, "fn": job_evaluate_exits,   "name": "Evaluar salidas"},
        {"id": "entries",   "hour": enh, "min": enm, "fn": job_evaluate_entries,  "name": "Evaluar entradas"},
        {"id": "fills",     "hour": ch,  "min": cm,  "fn": job_check_fills,      "name": "Verificar fills"},
        {"id": "morning",   "hour": mh,  "min": mm,  "fn": job_morning_check,    "name": "Morning check"},
    ]


def run_scheduler_loop():
    _build_jobs()
    last_run = {}

    logger.info(f"Scheduler loop iniciado — {len(JOBS)} jobs (US/Eastern)")
    for j in JOBS:
        logger.info(f"  {j['hour']:02d}:{j['min']:02d} ET — {j['name']}")

    while True:
        now_et = datetime.datetime.now(ET)
        today = now_et.date()

        if now_et.weekday() < 5:  # Lun-Vie
            for job in JOBS:
                if (now_et.hour == job["hour"]
                        and now_et.minute == job["min"]
                        and last_run.get(job["id"]) != today):
                    last_run[job["id"]] = today
                    logger.info(f"[SCHEDULER] Disparando: {job['name']}")
                    try:
                        job["fn"]()
                    except Exception as e:
                        logger.error(f"[SCHEDULER] Error en {job['name']}: {e}")
                        db.log_event("ERROR", f"Error en job {job['id']}", str(e))

        time.sleep(15)


# ─── ARRANQUE ─────────────────────────────────────────────────────────────────

def start_scheduler():
    logger.info("=" * 60)
    logger.info(f"Connors Live arrancando — PAPER_MODE={PAPER_MODE}")
    logger.info("=" * 60)

    db.init_db()

    app = conn_manager.connect()
    if app is None:
        logger.critical("No se pudo conectar a TWS — abortando")
        return None

    time.sleep(3)
    reconcile_on_startup()

    sched_thread = threading.Thread(
        target=run_scheduler_loop, name="SchedulerLoop", daemon=True)
    sched_thread.start()

    logger.info(f"Scheduler iniciado {'PAPER' if PAPER_MODE else 'REAL'}")
    db.log_event("INFO", "Connors Live iniciado", f"PAPER={PAPER_MODE}")
    return sched_thread
