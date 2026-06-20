# =============================================================================
# AutoInver Live — modules/execution.py
# Gestión de órdenes IBKR: MOC parent + bracket OCA (LMT TP + STP SL).
# =============================================================================

import math
import logging
import threading
from datetime import date
from typing import Optional, Tuple, Dict

from ibapi.order import Order
from ibapi.contract import Contract

from config import (CAPITAL_PCT, TAKE_PROFIT_PCT, STOP_LOSS_PCT,
                    PAPER_MODE)
from modules.connection import conn_manager, make_stock_contract
import db

logger = logging.getLogger(__name__)

# ─── CONSTRUCCIÓN DE ÓRDENES ──────────────────────────────────────────────────

def make_moc_order(action: str, quantity: int, parent_id: int = 0) -> Order:
    """
    Orden MOC (Market On Close).
    Se ejecuta al precio de cierre oficial del mercado.
    """
    order = Order()
    order.action          = action        # "BUY" o "SELL"
    order.orderType       = "MOC"
    order.totalQuantity   = quantity
    order.transmit        = False         # No transmitir hasta tener el bracket completo
    order.tif             = "DAY"
    order.eTradeOnly      = False
    order.firmQuoteOnly   = False
    if parent_id:
        order.parentId    = parent_id
    return order


def make_limit_order(action: str, quantity: int,
                     limit_price: float, parent_id: int,
                     oca_group: str, transmit: bool = False) -> Order:
    """
    Orden LMT para el Take Profit.
    Parte del grupo OCA: si se ejecuta, cancela el SL.
    """
    order = Order()
    order.action        = action
    order.orderType     = "LMT"
    order.totalQuantity = quantity
    order.lmtPrice      = round(limit_price, 2)
    order.parentId      = parent_id
    order.ocaGroup      = oca_group
    order.ocaType       = 1              # Cancel other on fill, reduce on partial
    order.tif           = "GTC"          # Good Till Cancelled (activo D+1)
    order.transmit      = transmit
    order.eTradeOnly    = False
    order.firmQuoteOnly = False
    return order


def make_stop_order(action: str, quantity: int,
                    stop_price: float, parent_id: int,
                    oca_group: str, transmit: bool = True) -> Order:
    """
    Orden STP para el Stop Loss.
    Parte del grupo OCA: si se ejecuta, cancela el TP.
    transmit=True en la última orden del bracket para enviarlo todo.
    """
    order = Order()
    order.action        = action
    order.orderType     = "STP"
    order.totalQuantity = quantity
    order.auxPrice      = round(stop_price, 2)   # auxPrice = precio del stop
    order.parentId      = parent_id
    order.ocaGroup      = oca_group
    order.ocaType       = 1
    order.tif           = "GTC"
    order.transmit      = transmit               # Última orden: transmitir todo
    order.eTradeOnly    = False
    order.firmQuoteOnly = False
    return order


# ─── CÁLCULO DE POSICIÓN ──────────────────────────────────────────────────────

def calc_shares(capital: float, price: float) -> int:
    """
    Calcular número de acciones a comprar.
    Usa el capital virtual pasado como argumento (compounding).
    """
    if price <= 0 or capital <= 0:
        return 0
    shares = math.floor(capital / price)
    logger.info(f"Shares: capital=${capital:.2f} / ${price:.2f} = {shares} acciones")
    return shares


# ─── ORDEN PRINCIPAL: MOC + BRACKET ───────────────────────────────────────────

def place_bracket_moc(ticker: str,
                       shares: int,
                       tp_price: float,
                       sl_price: float) -> Optional[Dict]:
    """
    Coloca una orden bracket completa para AutoInver:
    1. Orden MOC parent (compra al cierre)
    2. Orden LMT TP (venta si sube)
    3. Orden STP SL (venta si baja)

    El bracket OCA de IBKR garantiza que cuando se ejecute una,
    la otra se cancela automáticamente.

    Retorna dict con los 3 orderIds o None si falla.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error("Sin conexión TWS para place_bracket_moc")
        return None

    today     = date.today().isoformat()
    contract  = make_stock_contract(ticker)

    # IDs para el bracket
    parent_id = app.get_next_order_id()
    tp_id     = app.get_next_order_id()
    sl_id     = app.get_next_order_id()

    # Nombre único del grupo OCA
    oca_group = f"AUTOINVER_{today.replace('-','')}_{ticker}"

    logger.info(f"Colocando bracket MOC: {ticker} x{shares} "
                f"TP={tp_price:.4f} SL={sl_price:.4f} "
                f"parentId={parent_id} TP_id={tp_id} SL_id={sl_id}")

    # Construir las 3 órdenes
    parent_order = make_moc_order("BUY", shares)
    tp_order     = make_limit_order("SELL", shares, tp_price, parent_id, oca_group)
    sl_order     = make_stop_order("SELL",  shares, sl_price, parent_id, oca_group, transmit=True)

    # Enviar las 3 a IBKR (el transmit=True de la última las activa todas)
    try:
        app.placeOrder(parent_id, contract, parent_order)
        app.placeOrder(tp_id,     contract, tp_order)
        app.placeOrder(sl_id,     contract, sl_order)

        logger.info(f"Bracket enviado correctamente: "
                    f"parent={parent_id} tp={tp_id} sl={sl_id}")

        # Persistir en BD
        today_str = date.today().isoformat()
        db.save_order({
            "date":           today_str,
            "ibkr_order_id":  parent_id,
            "ibkr_tp_id":     tp_id,
            "ibkr_sl_id":     sl_id,
            "ticker":         ticker,
            "order_type":     "MOC",
            "status":         "SUBMITTED",
            "shares":         shares,
            "limit_price":    tp_price,
            "stop_price":     sl_price,
        })

        db.log_event("TRADE",
                     f"Bracket MOC enviado: {ticker}",
                     f"shares={shares} TP={tp_price:.4f} SL={sl_price:.4f} "
                     f"parentId={parent_id}")

        return {
            "parent_id": parent_id,
            "tp_id":     tp_id,
            "sl_id":     sl_id,
            "ticker":    ticker,
            "shares":    shares,
            "tp_price":  tp_price,
            "sl_price":  sl_price,
        }

    except Exception as e:
        logger.error(f"Error enviando bracket: {e}")
        db.log_event("ERROR", f"Error bracket {ticker}", str(e))
        return None


# ─── VERIFICAR EJECUCIÓN DE LA MOC ────────────────────────────────────────────

def check_parent_fill(parent_id: int, timeout: float = 30.0) -> Optional[float]:
    """
    Verifica si la orden MOC parent fue ejecutada.
    Retorna el precio de ejecución o None.
    """
    app = conn_manager.app
    if app is None:
        return None

    status = app.order_statuses.get(parent_id, {})
    if status.get("status") == "Filled":
        return status.get("avgFillPrice")

    # Esperar hasta timeout por si la actualización llega tarde
    deadline = __import__("time").time() + timeout
    import time
    while time.time() < deadline:
        status = app.order_statuses.get(parent_id, {})
        if status.get("status") == "Filled":
            price = status.get("avgFillPrice")
            logger.info(f"Orden {parent_id} ejecutada @{price:.4f}")
            return price
        time.sleep(1)

    logger.warning(f"Orden {parent_id} no ejecutada en {timeout}s")
    return None


# ─── CANCELAR ÓRDENES ─────────────────────────────────────────────────────────

def cancel_order(order_id: int):
    """Cancelar una orden específica en IBKR."""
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
        db.update_order_status(order_id, "CANCELLED")
        return True
    except Exception as e:
        logger.error(f"Error cancelando orden {order_id}: {e}")
        return False


def cancel_bracket(parent_id: int, tp_id: int, sl_id: int):
    """Cancelar el bracket completo si la MOC no se ejecutó."""
    logger.warning(f"Cancelando bracket: parent={parent_id} tp={tp_id} sl={sl_id}")
    cancel_order(parent_id)
    cancel_order(tp_id)
    cancel_order(sl_id)
    db.log_event("WARNING", "Bracket cancelado (MOC no ejecutada)",
                 f"parentId={parent_id}")


# ─── CIERRE FORZADO AL CIERRE ─────────────────────────────────────────────────

def close_position_market(ticker: str, shares: int) -> bool:
    """
    Vender al cierre (MOC) si el bracket no se ejecutó el día D+1.
    Se lanza a las 15:55 ET para que la MOC se ejecute al cierre de 16:00.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error(f"Sin conexión para cerrar posición {ticker}")
        return False

    order_id = app.get_next_order_id()
    contract = make_stock_contract(ticker)

    order = Order()
    order.action        = "SELL"
    order.orderType     = "MOC"
    order.totalQuantity = shares
    order.tif           = "DAY"
    order.transmit      = True
    order.eTradeOnly    = False
    order.firmQuoteOnly = False

    try:
        app.placeOrder(order_id, contract, order)
        logger.info(f"Cierre MOC enviado: {ticker} x{shares} orderId={order_id}")
        db.log_event("TRADE", f"Cierre forzado MOC {ticker}",
                     f"shares={shares} orderId={order_id}")
        return True
    except Exception as e:
        logger.error(f"Error cerrando posición {ticker}: {e}")
        db.log_event("ERROR", f"Error cierre forzado {ticker}", str(e))
        return False


# ─── RECONCILIACIÓN AL ARRANQUE ───────────────────────────────────────────────

def reconcile_on_startup():
    """
    Al arrancar el sistema, verificar si hay órdenes abiertas en IBKR
    que no estén reflejadas en SQLite. Sincronizar el estado.
    """
    open_trade = db.get_open_trade()
    if not open_trade:
        logger.info("Reconciliación: sin trades abiertos en BD")
        return

    logger.info(f"Reconciliando posición abierta: {open_trade['ticker']} "
                f"desde {open_trade['date_entry']}")

    app = conn_manager.app
    if app is None or not app.connected:
        logger.warning("Sin conexión TWS para reconciliar")
        return

    # Verificar posición real en IBKR
    ticker   = open_trade["ticker"]
    position = app.positions.get(ticker, {})

    if not position:
        # IBKR no tiene posición → el trade puede haberse cerrado mientras el sistema estaba caído
        logger.warning(f"IBKR no tiene posición en {ticker} pero BD dice que está abierta. "
                       f"Marcando como cerrada (necesita revisión manual).")
        db.log_event("WARNING",
                     f"Discrepancia: {ticker} abierto en BD pero no en IBKR",
                     "Revisar manualmente el P&L y cerrar el trade en BD")
        db.set_state("reconciliation_needed", f"{ticker}:{open_trade['date_entry']}")
    else:
        logger.info(f"Posición confirmada en IBKR: {ticker} "
                    f"qty={position.get('position')} avgCost={position.get('avgCost')}")
