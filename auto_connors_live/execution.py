# =============================================================================
# Connors Live — modules/execution.py
# Órdenes MOC simples (sin brackets). Entry=MOC BUY, Exit=MOC SELL.
# =============================================================================

import math
import time
import logging
from datetime import date
from typing import Optional, Dict

from ibapi.order import Order

from config import MAX_POSITIONS, INITIAL_CAPITAL
from modules.connection import conn_manager, make_etf_contract
import db

logger = logging.getLogger(__name__)


# ─── CONSTRUCCIÓN DE ÓRDENES ──────────────────────────────────────────────────

def make_moc_order(action: str, quantity: int) -> Order:
    """Orden MOC (Market On Close). Sin bracket, sin parent."""
    order = Order()
    order.action = action          # "BUY" o "SELL"
    order.orderType = "MOC"
    order.totalQuantity = quantity
    order.transmit = True          # Transmitir inmediatamente (no hay bracket)
    order.tif = "DAY"
    order.eTradeOnly = False
    order.firmQuoteOnly = False
    return order


# ─── CÁLCULO DE POSICIÓN ──────────────────────────────────────────────────────

def calc_shares(capital_per_slot: float, price: float) -> int:
    """Calcular shares para un slot. capital_per_slot = capital_total / MAX_POSITIONS."""
    if price <= 0 or capital_per_slot <= 0:
        return 0
    shares = math.floor(capital_per_slot / price)
    return shares


def get_capital_per_slot() -> float:
    """
    Capital por slot = capital_virtual / MAX_POSITIONS.
    SIEMPRE divide por MAX_POSITIONS (2), incluso si solo hay 1 candidato.
    Esto replica el backtest que reserva espacio para max_pos=2.
    """
    capital = db.get_virtual_capital()
    if capital is None:
        capital = float(INITIAL_CAPITAL)
    return capital / MAX_POSITIONS


# ─── ENVIAR ORDEN DE ENTRADA (MOC BUY) ───────────────────────────────────────

def place_entry_order(ticker: str, price_ref: float) -> Optional[Dict]:
    """
    Envía MOC BUY para un ETF.
    price_ref: precio de cierre actual (para calcular shares).
    Retorna dict con orderId y detalles, o None si falla.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error("Sin conexión TWS para entry order")
        return None

    capital_per_slot = get_capital_per_slot()
    shares = calc_shares(capital_per_slot, price_ref)

    if shares <= 0:
        logger.error(f"Shares=0 para {ticker}: capital_slot=${capital_per_slot:.2f} price=${price_ref:.2f}")
        return None

    contract = make_etf_contract(ticker)
    order_id = app.get_next_order_id()
    order = make_moc_order("BUY", shares)

    try:
        app.placeOrder(order_id, contract, order)
        allocated = shares * price_ref  # Aproximación, fill real puede variar

        logger.info(f"MOC BUY enviada: {ticker} x{shares} orderId={order_id} "
                    f"capital_slot=${capital_per_slot:.2f}")

        db.log_event("TRADE", f"MOC BUY enviada: {ticker}",
                     f"shares={shares} orderId={order_id} ref_price=${price_ref:.2f}")

        return {
            "order_id": order_id,
            "ticker": ticker,
            "shares": shares,
            "price_ref": price_ref,
            "allocated": allocated,
        }

    except Exception as e:
        logger.error(f"Error enviando MOC BUY {ticker}: {e}")
        db.log_event("ERROR", f"Error MOC BUY {ticker}", str(e))
        return None


# ─── ENVIAR ORDEN DE SALIDA (MOC SELL) ────────────────────────────────────────

def place_exit_order(ticker: str, shares: int) -> Optional[Dict]:
    """
    Envía MOC SELL para cerrar posición.
    Retorna dict con orderId o None si falla.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error(f"Sin conexión TWS para exit order {ticker}")
        return None

    contract = make_etf_contract(ticker)
    order_id = app.get_next_order_id()
    order = make_moc_order("SELL", shares)

    try:
        app.placeOrder(order_id, contract, order)

        logger.info(f"MOC SELL enviada: {ticker} x{shares} orderId={order_id}")
        db.log_event("TRADE", f"MOC SELL enviada: {ticker}",
                     f"shares={shares} orderId={order_id}")

        return {
            "order_id": order_id,
            "ticker": ticker,
            "shares": shares,
        }

    except Exception as e:
        logger.error(f"Error enviando MOC SELL {ticker}: {e}")
        db.log_event("ERROR", f"Error MOC SELL {ticker}", str(e))
        return None


# ─── VERIFICAR FILL ───────────────────────────────────────────────────────────

def check_fill(order_id: int, timeout: float = 60.0) -> Optional[float]:
    """
    Espera hasta que una orden sea ejecutada.
    Retorna precio de ejecución o None si no se ejecutó en timeout.
    """
    app = conn_manager.app
    if app is None:
        return None

    deadline = time.time() + timeout
    while time.time() < deadline:
        status = app.order_statuses.get(order_id, {})
        if status.get("status") == "Filled":
            price = status.get("avgFillPrice")
            logger.info(f"Orden {order_id} ejecutada @{price:.4f}")
            return price
        time.sleep(1)

    logger.warning(f"Orden {order_id} no ejecutada en {timeout}s")
    return None


# ─── CANCELAR ORDEN ───────────────────────────────────────────────────────────

def cancel_order(order_id: int) -> bool:
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error(f"Sin conexión para cancelar orden {order_id}")
        return False
    try:
        try:
            app.cancelOrder(order_id, "")
        except TypeError:
            app.cancelOrder(order_id)
        logger.info(f"Orden {order_id} cancelada")
        return True
    except Exception as e:
        logger.error(f"Error cancelando orden {order_id}: {e}")
        return False


# ─── RECONCILIACIÓN AL ARRANQUE ───────────────────────────────────────────────

def reconcile_on_startup():
    """
    Verificar posiciones abiertas en BD vs IBKR.
    Detectar discrepancias.
    """
    open_trades = db.get_open_trades()
    if not open_trades:
        logger.info("Reconciliación: sin trades abiertos en BD")
        return

    app = conn_manager.app
    if app is None or not app.connected:
        logger.warning("Sin conexión TWS para reconciliar")
        return

    # Esperar a que las posiciones se carguen
    time.sleep(2)

    for trade in open_trades:
        ticker = trade["ticker"]
        position = app.positions.get(ticker, {})

        if not position:
            logger.warning(f"DISCREPANCIA: {ticker} abierto en BD pero no en IBKR")
            db.log_event("WARNING",
                         f"Discrepancia: {ticker} en BD pero no en IBKR",
                         f"trade_id={trade['id']} entry={trade['date_entry']}")
        else:
            logger.info(f"Posición confirmada: {ticker} "
                        f"qty={position.get('position')} avgCost={position.get('avgCost')}")
