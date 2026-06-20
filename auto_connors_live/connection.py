# =============================================================================
# Connors Live — modules/connection.py
# Conexión a IB Gateway. Mismo patrón que v1.4 pero clientId=44.
# =============================================================================

import time
import logging
import threading
from typing import Optional, Callable

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract

from config import (TWS_HOST, TWS_PORT, TWS_CLIENT_ID, TWS_ACCOUNT_ID,
                    RECONNECT_DELAY_BASE, RECONNECT_DELAY_MAX, RECONNECT_MAX_RETRIES)
import db

logger = logging.getLogger(__name__)


# ─── IBKR APP ─────────────────────────────────────────────────────────────────

class IBKRApp(EWrapper, EClient):

    def __init__(self):
        EWrapper.__init__(self)
        EClient.__init__(self, self)
        self.connected = False
        self.next_order_id = None
        self._order_id_event = threading.Event()
        self._lock = threading.Lock()
        self.order_statuses: dict = {}
        self.positions: dict = {}
        self.account_value: float = 0.0

    # ── EWrapper callbacks ────────────────────────────────────────────────

    def nextValidId(self, orderId: int):
        logger.info(f"TWS conectado. orderId={orderId}")
        self.next_order_id = orderId
        self.connected = True
        self._order_id_event.set()
        db.set_state("tws_connected", "true")
        db.set_state("tws_last_connect", time.strftime("%Y-%m-%d %H:%M:%S"))
        db.log_event("INFO", "TWS conectado", f"orderId={orderId}")

    def connectionClosed(self):
        logger.warning("Conexión TWS cerrada")
        self.connected = False
        db.set_state("tws_connected", "false")
        db.log_event("WARNING", "Conexión TWS cerrada")

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=""):
        informational = {2104, 2106, 2158, 2119, 2103, 2105}
        if errorCode in informational:
            logger.debug(f"TWS info [{errorCode}]: {errorString}")
            return
        level = "WARNING" if errorCode < 2000 else "ERROR"
        msg = f"TWS error reqId={reqId} code={errorCode}: {errorString}"
        if level == "WARNING":
            logger.warning(msg)
        else:
            logger.error(msg)
        db.log_event(level, f"TWS error {errorCode}", msg)

    def tickPrice(self, reqId, tickType, price, attrib):
        """Callback para reqMktData. tickType 4 = LAST price."""
        # tickType: 1=bid, 2=ask, 4=last, 6=high, 7=low, 9=close
        if tickType == 4 and price > 0:  # LAST price
            if hasattr(self, '_snapshot_prices') and reqId in self._snapshot_prices:
                self._snapshot_prices[reqId]["price"] = price
                self._snapshot_prices[reqId]["event"].set()

    def tickSnapshotEnd(self, reqId):
        """Snapshot completado — señalizar incluso si no llegó LAST price."""
        if hasattr(self, '_snapshot_prices') and reqId in self._snapshot_prices:
            self._snapshot_prices[reqId]["event"].set()

    def orderStatus(self, orderId, status, filled, remaining, avgFillPrice,
                    permId, parentId, lastFillPrice, clientId, whyHeld, mktCapPrice):
        logger.info(f"Orden {orderId}: {status} filled={filled} @{avgFillPrice:.4f}")
        self.order_statuses[orderId] = {
            "status": status, "filled": filled,
            "avgFillPrice": avgFillPrice, "remaining": remaining
        }

    def execDetails(self, reqId, contract, execution):
        logger.info(f"Ejecución: {contract.symbol} {execution.shares}@{execution.price} "
                    f"side={execution.side} orderId={execution.orderId}")
        db.log_event("TRADE", f"Ejecución {contract.symbol}",
                     f"shares={execution.shares} price={execution.price} "
                     f"side={execution.side} orderId={execution.orderId}")

    def updateAccountValue(self, key, val, currency, accountName):
        if key == "NetLiquidation" and currency in ("USD", "EUR", "BASE"):
            try:
                v = float(val)
                if v > 0:
                    self.account_value = v
            except ValueError:
                pass

    def updatePortfolio(self, contract, position, marketPrice, marketValue,
                        averageCost, unrealizedPNL, realizedPNL, accountName):
        if position != 0:
            self.positions[contract.symbol] = {
                "position": position,
                "marketPrice": marketPrice,
                "avgCost": averageCost,
                "unrealizedPNL": unrealizedPNL,
            }
        elif contract.symbol in self.positions:
            del self.positions[contract.symbol]

    # ── Helpers ───────────────────────────────────────────────────────────

    def get_next_order_id(self) -> int:
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def wait_for_connection(self, timeout: float = 15.0) -> bool:
        return self._order_id_event.wait(timeout=timeout)


# ─── CONTRATOS ETF ────────────────────────────────────────────────────────────

def make_etf_contract(ticker: str) -> Contract:
    """Contrato para ETFs — exchange SMART, tipo STK."""
    contract = Contract()
    contract.symbol = ticker
    contract.secType = "STK"
    contract.exchange = "SMART"
    contract.currency = "USD"
    # ETFs no necesitan primaryExch generalmente
    return contract


# ─── GESTOR DE CONEXIÓN ──────────────────────────────────────────────────────

class ConnectionManager:

    def __init__(self):
        self.app: Optional[IBKRApp] = None
        self._reconnect_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._retry_count = 0

    def connect(self) -> Optional[IBKRApp]:
        self._stop_event.clear()
        return self._do_connect()

    def _do_connect(self) -> Optional[IBKRApp]:
        self.app = IBKRApp()
        try:
            logger.info(f"Conectando a TWS {TWS_HOST}:{TWS_PORT} clientId={TWS_CLIENT_ID}")
            self.app.connect(TWS_HOST, TWS_PORT, TWS_CLIENT_ID)

            msg_thread = threading.Thread(
                target=self.app.run, name="IBKRMsgThread", daemon=True)
            msg_thread.start()

            if not self.app.wait_for_connection(timeout=20):
                logger.error("Timeout esperando TWS")
                self.app.disconnect()
                return None

            self._retry_count = 0
            db.log_event("INFO", "Conexión TWS establecida")
            self.app.reqAccountUpdates(True, TWS_ACCOUNT_ID)
            return self.app

        except Exception as e:
            logger.error(f"Error conectando TWS: {e}")
            db.log_event("ERROR", "Error conexión TWS", str(e))
            return None

    def _handle_disconnect(self):
        if self._stop_event.is_set():
            return
        if self._reconnect_thread and self._reconnect_thread.is_alive():
            return
        self._reconnect_thread = threading.Thread(
            target=self._reconnect_loop, name="IBKRReconnectThread", daemon=True)
        self._reconnect_thread.start()

    def _reconnect_loop(self):
        while not self._stop_event.is_set():
            self._retry_count += 1
            if self._retry_count > RECONNECT_MAX_RETRIES:
                logger.critical(f"Máx reintentos ({RECONNECT_MAX_RETRIES})")
                db.log_event("ERROR", "Reconexión fallida",
                             f"Máx reintentos ({RECONNECT_MAX_RETRIES})")
                break

            delay = min(RECONNECT_DELAY_BASE * (2 ** (self._retry_count - 1)),
                        RECONNECT_DELAY_MAX)
            logger.info(f"Reconexión intento {self._retry_count} en {delay}s")
            time.sleep(delay)

            app = self._do_connect()
            if app is not None:
                logger.info("Reconexión exitosa")
                db.log_event("INFO", "Reconexión exitosa")
                break

    def disconnect(self):
        self._stop_event.set()
        if self.app and self.app.isConnected():
            self.app.reqAccountUpdates(False, TWS_ACCOUNT_ID)
            self.app.disconnect()
        logger.info("Desconectado de TWS")

    @property
    def is_connected(self) -> bool:
        return self.app is not None and self.app.connected


# Instancia global
conn_manager = ConnectionManager()
