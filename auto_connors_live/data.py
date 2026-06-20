# =============================================================================
# Connors Live — modules/data.py
# Datos de precios:
#   - Polygon.io (Massive): cierres históricos DEFINITIVOS (hasta ayer)
#   - IBKR: precio actual en tiempo real (hoy)
# Para RSI(2) se necesitan ~10 cierres históricos + el precio actual.
# =============================================================================

import logging
import time
import threading
from datetime import date, timedelta
from typing import Optional, List, Dict

import requests

from config import POLYGON_API_KEY, UNIVERSE, RSI_LOOKBACK_DAYS

logger = logging.getLogger(__name__)

BASE_URL = "https://api.polygon.io/v2/aggs/ticker"
REQUEST_DELAY = 0.25  # Segundos entre requests (plan gratuito: 5 req/min)


# ─── POLYGON: CIERRES HISTÓRICOS (hasta ayer) ────────────────────────────────

def _fetch_daily_bars(ticker: str, from_date: str, to_date: str) -> Optional[List[Dict]]:
    """
    Descarga barras diarias OHLCV de Polygon.io para un ticker.
    to_date debe ser AYER o anterior — nunca hoy (barra incompleta).
    Retorna lista de dicts [{date, open, high, low, close, volume}, ...] o None.
    """
    url = (f"{BASE_URL}/{ticker}/range/1/day/{from_date}/{to_date}"
           f"?adjusted=true&sort=asc&limit=500&apiKey={POLYGON_API_KEY}")

    try:
        r = requests.get(url, timeout=15)
        if r.status_code == 403:
            logger.error(f"Polygon 403 para {ticker} — verifica API key y plan")
            return None
        r.raise_for_status()
        data = r.json()

        if data.get("status") == "ERROR":
            logger.error(f"Polygon error para {ticker}: {data.get('message', '')}")
            return None

        results = data.get("results", [])
        if not results:
            logger.warning(f"Sin resultados Polygon para {ticker} ({from_date} a {to_date})")
            return None

        bars = []
        for b in results:
            bar_date = date.fromtimestamp(b["t"] / 1000).isoformat()
            bars.append({
                "date":   bar_date,
                "open":   b["o"],
                "high":   b["h"],
                "low":    b["l"],
                "close":  b["c"],
                "volume": b.get("v", 0),
            })

        logger.debug(f"{ticker}: {len(bars)} barras históricas descargadas (Polygon)")
        return bars

    except requests.RequestException as e:
        logger.error(f"Error HTTP descargando {ticker}: {e}")
        return None


def fetch_historical_closes(ticker: str,
                            lookback_days: int = RSI_LOOKBACK_DAYS) -> Optional[List[float]]:
    """
    Retorna cierres históricos DEFINITIVOS (hasta ayer, nunca hoy).
    Orden cronológico.
    """
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    from_date = (date.today() - timedelta(days=lookback_days + 10)).isoformat()

    bars = _fetch_daily_bars(ticker, from_date, yesterday)
    if not bars:
        return None

    closes = [b["close"] for b in bars]
    return closes


def fetch_all_historical_closes(tickers: List[str] = None,
                                lookback_days: int = RSI_LOOKBACK_DAYS
                                ) -> Dict[str, List[float]]:
    """
    Descarga cierres históricos de todos los tickers (hasta ayer).
    Respeta rate limit con delay entre requests.
    """
    if tickers is None:
        tickers = UNIVERSE

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    from_date = (date.today() - timedelta(days=lookback_days + 10)).isoformat()

    result = {}
    errors = []

    for i, ticker in enumerate(tickers):
        if i > 0:
            time.sleep(REQUEST_DELAY)

        bars = _fetch_daily_bars(ticker, from_date, yesterday)
        if bars and len(bars) >= 3:  # Mínimo 3 barras para RSI(2)
            result[ticker] = [b["close"] for b in bars]
        else:
            errors.append(ticker)
            logger.warning(f"{ticker}: datos insuficientes ({len(bars) if bars else 0} barras)")

    logger.info(f"Datos históricos: {len(result)}/{len(tickers)} ETFs OK"
                + (f", errores: {errors}" if errors else ""))
    return result


# ─── IBKR: PRECIO ACTUAL EN TIEMPO REAL ──────────────────────────────────────

def get_current_price(ticker: str, timeout: float = 15.0) -> Optional[float]:
    """
    Obtiene el precio actual (last price) de un ETF via IBKR reqMktData snapshot.
    Requiere conexión TWS activa.
    Retorna precio o None si no disponible.
    """
    from modules.connection import conn_manager, make_etf_contract

    app = conn_manager.app
    if app is None or not app.connected:
        logger.error(f"Sin conexión TWS para precio actual de {ticker}")
        return None

    contract = make_etf_contract(ticker)
    req_id = app.get_next_order_id()

    # Preparar almacén para snapshot
    if not hasattr(app, '_snapshot_prices'):
        app._snapshot_prices = {}
    price_event = threading.Event()
    app._snapshot_prices[req_id] = {"price": None, "event": price_event}

    try:
        # snapshot=True → una sola lectura, no streaming
        app.reqMktData(req_id, contract, "", True, False, [])

        # Esperar respuesta
        price_event.wait(timeout=timeout)

        result = app._snapshot_prices.get(req_id, {})
        price = result.get("price")

        if price and price > 0:
            logger.debug(f"{ticker} precio actual: ${price:.2f} (IBKR)")
            return price
        else:
            logger.warning(f"Sin precio actual para {ticker} (timeout o sin datos)")
            return None

    except Exception as e:
        logger.error(f"Error obteniendo precio actual de {ticker}: {e}")
        return None
    finally:
        app._snapshot_prices.pop(req_id, None)
        try:
            app.cancelMktData(req_id)
        except:
            pass


def get_all_current_prices(tickers: List[str] = None,
                           timeout: float = 15.0) -> Dict[str, float]:
    """
    Obtiene precios actuales de todos los ETFs del universo via IBKR.
    Retorna dict {ticker: price} para los que tengan datos.
    """
    if tickers is None:
        tickers = UNIVERSE

    result = {}
    for ticker in tickers:
        price = get_current_price(ticker, timeout=timeout)
        if price is not None:
            result[ticker] = price

    logger.info(f"Precios actuales: {len(result)}/{len(tickers)} ETFs (IBKR)")
    return result


# ─── COMBINADO: CIERRES HISTÓRICOS + PRECIO ACTUAL ───────────────────────────

def fetch_closes_with_current(ticker: str,
                              lookback_days: int = RSI_LOOKBACK_DAYS
                              ) -> Optional[List[float]]:
    """
    Retorna serie de cierres para calcular RSI(2):
    [cierre_hace_N_días, ..., cierre_ayer, precio_actual_hoy]
    
    - Cierres históricos: Polygon (definitivos)
    - Precio actual: IBKR (tiempo real)
    """
    hist = fetch_historical_closes(ticker, lookback_days)
    if hist is None:
        logger.warning(f"{ticker}: sin datos históricos de Polygon")
        return None

    current = get_current_price(ticker)
    if current is None:
        logger.warning(f"{ticker}: sin precio actual de IBKR, usando solo históricos")
        return hist  # Fallback: solo históricos (último cierre es de ayer)

    return hist + [current]


def fetch_all_closes_with_current(tickers: List[str] = None,
                                  lookback_days: int = RSI_LOOKBACK_DAYS
                                  ) -> Dict[str, List[float]]:
    """
    Descarga cierres históricos (Polygon) + precio actual (IBKR) de todos los ETFs.
    Retorna dict {ticker: [cierre_hist_1, ..., cierre_ayer, precio_hoy]}
    """
    if tickers is None:
        tickers = UNIVERSE

    # 1. Históricos de Polygon (batch con rate limit)
    hist_data = fetch_all_historical_closes(tickers, lookback_days)

    # 2. Precios actuales de IBKR
    current_prices = get_all_current_prices(tickers)

    # 3. Combinar
    result = {}
    for ticker in tickers:
        hist = hist_data.get(ticker)
        if hist is None:
            continue

        current = current_prices.get(ticker)
        if current is not None:
            result[ticker] = hist + [current]
        else:
            result[ticker] = hist  # Solo históricos como fallback

    logger.info(f"Datos combinados: {len(result)}/{len(tickers)} ETFs "
                f"({len(current_prices)} con precio actual IBKR)")
    return result


# ─── UTILIDADES ───────────────────────────────────────────────────────────────

def test_polygon_api_key() -> bool:
    """Verifica que la API key de Polygon funciona."""
    yesterday = (date.today() - timedelta(days=3)).isoformat()
    today = (date.today() - timedelta(days=1)).isoformat()
    url = (f"{BASE_URL}/SPY/range/1/day/{yesterday}/{today}"
           f"?adjusted=true&sort=asc&limit=5&apiKey={POLYGON_API_KEY}")
    try:
        r = requests.get(url, timeout=10)
        data = r.json()
        ok = r.status_code == 200 and data.get("resultsCount", 0) > 0
        if ok:
            logger.info("Polygon API key verificada OK")
        else:
            logger.error(f"Polygon API key inválida: {data.get('message', r.status_code)}")
        return ok
    except Exception as e:
        logger.error(f"Error verificando API key: {e}")
        return False
