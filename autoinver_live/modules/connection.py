# =============================================================================
# AutoInver Live — modules/connection.py
# Gestor de conexión a TWS con reconexión automática y backoff exponencial.
# Thread-safe. Singleton accesible desde cualquier módulo.
# =============================================================================

import time
import logging
import threading
from typing import Optional, Callable

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.order import Order

from config import TWS_HOST, TWS_PORT, TWS_CLIENT_ID
from config import RECONNECT_DELAY_BASE, RECONNECT_DELAY_MAX, RECONNECT_MAX_RETRIES
import db

logger = logging.getLogger(__name__)


# ─── IBKR APP (EWrapper + EClient) ────────────────────────────────────────────

class IBKRApp(EWrapper, EClient):
    """
    Clase principal de conexión a IBKR TWS.
    Combina EWrapper (callbacks) y EClient (envío de mensajes).
    """

    def __init__(self):
        EWrapper.__init__(self)
        EClient.__init__(self, self)

        # Estado de conexión
        self.connected         = False
        self.next_order_id     = None
        self._order_id_event   = threading.Event()

        # Callbacks registrados por otros módulos
        self._callbacks: dict[str, list[Callable]] = {}

        # Lock para operaciones thread-safe
        self._lock = threading.Lock()

        # Almacén temporal de datos de mercado
        self.market_data:  dict = {}
        self.historical_data: dict = {}
        self._hist_events: dict[int, threading.Event] = {}

        # Estado de órdenes
        self.order_statuses: dict[int, dict] = {}
        self.positions: dict[str, dict] = {}
        self.account_value: float = 0.0

    # ── EWrapper callbacks ────────────────────────────────────────────────────

    def nextValidId(self, orderId: int):
        """TWS confirma conexión y envía el primer orderId válido."""
        logger.info(f"TWS conectado. Primer orderId válido: {orderId}")
        self.next_order_id = orderId
        self.connected = True
        self._order_id_event.set()
        db.set_state("tws_connected", "true")
        db.set_state("tws_last_connect", time.strftime("%Y-%m-%d %H:%M:%S"))
        db.log_event("INFO", "TWS conectado", f"orderId={orderId}")
        self._fire("on_connected", orderId)

    def connectionClosed(self):
        logger.warning("Conexión TWS cerrada")
        self.connected = False
        db.set_state("tws_connected", "false")
        db.log_event("WARNING", "Conexión TWS cerrada")
        self._fire("on_disconnected")

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=""):
        # Códigos informativos, no errores reales
        informational = {2104, 2106, 2158, 2119, 2103, 2105}
        if errorCode in informational:
            logger.debug(f"TWS info [{errorCode}]: {errorString}")
            return

        level = "WARNING" if errorCode < 2000 else "ERROR"
        msg = f"TWS error reqId={reqId} code={errorCode}: {errorString}"
        logger.warning(msg) if level == "WARNING" else logger.error(msg)
        db.log_event(level, f"TWS error {errorCode}", msg)
        self._fire("on_error", reqId, errorCode, errorString)

    def orderStatus(self, orderId, status, filled, remaining, avgFillPrice,
                    permId, parentId, lastFillPrice, clientId, whyHeld, mktCapPrice):
        logger.info(f"Orden {orderId}: {status} | filled={filled} @{avgFillPrice:.4f}")
        self.order_statuses[orderId] = {
            "status": status, "filled": filled,
            "avgFillPrice": avgFillPrice, "remaining": remaining
        }
        db.update_order_status(
            orderId, status,
            filled_price=avgFillPrice if filled > 0 else None
        )
        self._fire("on_order_status", orderId, status, filled, avgFillPrice)

    def execDetails(self, reqId, contract, execution):
        logger.info(f"Ejecución: {contract.symbol} {execution.shares}@{execution.price} "
                    f"side={execution.side} orderId={execution.orderId}")
        db.log_event("TRADE",
                     f"Ejecución {contract.symbol}",
                     f"shares={execution.shares} price={execution.price} "
                     f"side={execution.side} orderId={execution.orderId}")
        self._fire("on_execution", contract, execution)

    def historicalData(self, reqId, bar):
        if reqId not in self.historical_data:
            self.historical_data[reqId] = []
        self.historical_data[reqId].append({
            "date":   bar.date,
            "open":   bar.open,
            "high":   bar.high,
            "low":    bar.low,
            "close":  bar.close,
            "volume": bar.volume,
        })

    def historicalDataEnd(self, reqId, start, end):
        logger.debug(f"HistoricalData completado reqId={reqId}")
        if reqId in self._hist_events:
            self._hist_events[reqId].set()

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

    # ── Helpers ───────────────────────────────────────────────────────────────

    def get_next_order_id(self) -> int:
        """Obtener y reservar el siguiente orderId de forma thread-safe."""
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def wait_for_connection(self, timeout: float = 15.0) -> bool:
        """Bloquea hasta que TWS confirme conexión o se agote el timeout."""
        return self._order_id_event.wait(timeout=timeout)

    def get_historical_data(self, ticker: str, duration: str = "400 D",
                            bar_size: str = "1 day") -> Optional[list]:
        """
        Solicita datos históricos y bloquea hasta recibirlos.
        Retorna lista de barras OHLCV o None si falla.
        """
        contract = make_stock_contract(ticker)
        req_id = self.get_next_order_id()

        event = threading.Event()
        self._hist_events[req_id] = event
        self.historical_data[req_id] = []

        self.reqHistoricalData(
            req_id, contract, "",   # endDateTime = "" → hasta ahora
            duration, bar_size,
            "TRADES", 1, 1, False, []
        )

        ok = event.wait(timeout=30)
        data = self.historical_data.pop(req_id, [])
        self._hist_events.pop(req_id, None)

        if not ok or not data:
            logger.warning(f"Sin datos históricos para {ticker}")
            return None
        return data

    def register_callback(self, event: str, fn: Callable):
        self._callbacks.setdefault(event, []).append(fn)

    def _fire(self, event: str, *args, **kwargs):
        for fn in self._callbacks.get(event, []):
            try:
                fn(*args, **kwargs)
            except Exception as e:
                logger.error(f"Error en callback {event}: {e}")


# ─── HELPERS DE CONTRATOS ─────────────────────────────────────────────────────

def make_stock_contract(ticker: str, currency: str = "USD") -> Contract:
    # Exchange mapping del servidor original — evita errores de routing SMART
    PRIMARY_EXCH = {
        'COIN':  'NASDAQ', 'PLTR':  'NASDAQ', 'RIVN': 'NASDAQ',
        'SOFI':  'NASDAQ', 'ROKU':  'NASDAQ', 'DKNG': 'NASDAQ',
        'ARM':   'NASDAQ', 'SMCI':  'NASDAQ',
        'SHOP':  'NYSE',   'UBER':  'NYSE',   'CRM':  'NYSE',
        'SNAP':  'NYSE',
    }
    contract = Contract()
    contract.symbol   = ticker
    contract.secType  = "STK"
    contract.exchange = "SMART"
    contract.currency = currency
    if ticker in PRIMARY_EXCH:
        contract.primaryExch = PRIMARY_EXCH[ticker]
    return contract


# ─── GESTOR DE CONEXIÓN CON RECONEXIÓN ────────────────────────────────────────

class ConnectionManager:
    """
    Gestiona el ciclo de vida de la conexión a TWS:
    - Conexión inicial
    - Hilo de mensajes (app.run())
    - Reconexión automática con backoff exponencial
    """

    def __init__(self):
        self.app: Optional[IBKRApp] = None
        self._reconnect_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._retry_count = 0
        self._on_ready_callbacks: list[Callable] = []

    def connect(self) -> IBKRApp:
        """Conectar a TWS. Retorna la app lista para usar."""
        self._stop_event.clear()
        return self._do_connect()

    def _do_connect(self) -> Optional[IBKRApp]:
        """Intento de conexión individual."""
        self.app = IBKRApp()

        # Registrar handler de desconexión para reconexión automática
        self.app.register_callback("on_disconnected", self._handle_disconnect)

        try:
            logger.info(f"Conectando a TWS {TWS_HOST}:{TWS_PORT} clientId={TWS_CLIENT_ID}")
            self.app.connect(TWS_HOST, TWS_PORT, TWS_CLIENT_ID)

            # Hilo dedicado para la lectura del socket
            msg_thread = threading.Thread(
                target=self.app.run,
                name="IBKRMsgThread",
                daemon=True
            )
            msg_thread.start()

            # Esperar confirmación de conexión
            if not self.app.wait_for_connection(timeout=20):
                logger.error("Timeout esperando confirmación de TWS")
                self.app.disconnect()
                return None

            self._retry_count = 0
            db.log_event("INFO", "Conexión TWS establecida")

            # Suscribir a datos de cuenta
            from config import TWS_ACCOUNT_ID
            self.app.reqAccountUpdates(True, TWS_ACCOUNT_ID)

            for cb in self._on_ready_callbacks:
                cb(self.app)

            return self.app

        except Exception as e:
            logger.error(f"Error conectando a TWS: {e}")
            db.log_event("ERROR", "Error de conexión TWS", str(e))
            return None

    def _handle_disconnect(self):
        """Lanzado por on_disconnected. Inicia reconexión en hilo separado."""
        if self._stop_event.is_set():
            return
        if self._reconnect_thread and self._reconnect_thread.is_alive():
            return  # ya hay reconexión en curso

        self._reconnect_thread = threading.Thread(
            target=self._reconnect_loop,
            name="IBKRReconnectThread",
            daemon=True
        )
        self._reconnect_thread.start()

    def _reconnect_loop(self):
        """Reconexión con backoff exponencial."""
        while not self._stop_event.is_set():
            self._retry_count += 1

            if self._retry_count > RECONNECT_MAX_RETRIES:
                msg = f"Máximo de reintentos alcanzado ({RECONNECT_MAX_RETRIES})"
                logger.critical(msg)
                db.log_event("ERROR", "Reconexión TWS fallida", msg)
                db.set_state("tws_connected", "false")
                break

            delay = min(
                RECONNECT_DELAY_BASE * (2 ** (self._retry_count - 1)),
                RECONNECT_DELAY_MAX
            )
            logger.info(f"Reconexión TWS intento {self._retry_count} en {delay}s...")
            db.log_event("WARNING", f"Reconexión TWS intento {self._retry_count}",
                         f"espera {delay}s")

            time.sleep(delay)

            app = self._do_connect()
            if app is not None:
                logger.info("Reconexión exitosa")
                db.log_event("INFO", "Reconexión TWS exitosa",
                             f"después de {self._retry_count} intentos")
                break

    def disconnect(self):
        """Desconexión controlada."""
        self._stop_event.set()
        if self.app and self.app.isConnected():
            from config import TWS_ACCOUNT_ID
            self.app.reqAccountUpdates(False, TWS_ACCOUNT_ID)
            self.app.disconnect()
        logger.info("Desconectado de TWS")

    def on_ready(self, callback: Callable):
        """Registrar callback que se ejecuta cuando la conexión está lista."""
        self._on_ready_callbacks.append(callback)
        return self  # chainable

    @property
    def is_connected(self) -> bool:
        return self.app is not None and self.app.connected


# ─── INSTANCIA GLOBAL ─────────────────────────────────────────────────────────
# Se importa desde cualquier módulo: `from modules.connection import conn_manager`

conn_manager = ConnectionManager()
