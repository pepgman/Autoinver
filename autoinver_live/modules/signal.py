# =============================================================================
# AutoInver Live — modules/signal.py
# Cálculo de RSI(10) Wilder, score compuesto v1.4, y selección de señal diaria.
# =============================================================================

import json
import logging
import numpy as np
from datetime import date
from typing import Dict, List, Optional, Tuple

from config import (UNIVERSE, RSI_PERIOD, RSI_LOOKBACK,
                    TAKE_PROFIT_PCT, STOP_LOSS_PCT)
import db
from modules.connection import conn_manager, make_stock_contract

logger = logging.getLogger(__name__)


# ─── HELPER DURACIÓN IBKR ────────────────────────────────────────────────────

def _ibkr_duration(days: int) -> str:
    """Convierte días a formato de duración IBKR (max 365 D, luego usa Y)."""
    if days <= 365:
        return f"{days} D"
    years = (days // 365) + 1
    return f"{years} Y"


# ─── RSI WILDER ───────────────────────────────────────────────────────────────

def calc_rsi_wilder(closes: List[float], period: int = RSI_PERIOD) -> float:
    """
    RSI de Wilder (EMA suavizado, no EMA estándar).
    Fórmula:
        avg_gain = Wilder EMA de subidas
        avg_loss = Wilder EMA de bajadas
        RS  = avg_gain / avg_loss
        RSI = 100 - (100 / (1 + RS))

    Requiere al menos period * 3 observaciones para estabilizarse.
    """
    if len(closes) < period + 1:
        raise ValueError(f"Se necesitan al menos {period + 1} cierres, hay {len(closes)}")

    prices = np.array(closes, dtype=float)
    deltas = np.diff(prices)

    gains  = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    # Inicializar con media simple del primer período
    avg_gain = gains[:period].mean()
    avg_loss = losses[:period].mean()

    # Suavizado Wilder para el resto
    alpha = 1.0 / period
    for i in range(period, len(deltas)):
        avg_gain = avg_gain * (1 - alpha) + gains[i] * alpha
        avg_loss = avg_loss * (1 - alpha) + losses[i] * alpha

    if avg_loss == 0 and avg_gain == 0:
        return 50.0   # precio estático — sin movimiento, RSI neutro
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 4)


# ─── DESCARGA DE DATOS ────────────────────────────────────────────────────────

def fetch_closes(ticker: str, lookback: int = RSI_LOOKBACK) -> Optional[List[float]]:
    """
    Descarga datos históricos diarios de IBKR para un ticker.
    Retorna lista de precios de cierre ordenados cronológicamente.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error("Sin conexión TWS para fetch_closes")
        return None

    duration = _ibkr_duration(lookback)
    bars = app.get_historical_data(ticker, duration=duration, bar_size="1 day")

    if not bars:
        logger.warning(f"Sin datos históricos para {ticker}")
        return None

    closes = [b["close"] for b in bars if b["close"] > 0]
    logger.debug(f"{ticker}: {len(closes)} cierres descargados")
    return closes


def fetch_daily_bars(ticker: str, lookback: int = RSI_LOOKBACK) -> Optional[List[Dict]]:
    """
    Descarga datos históricos diarios OHLCV de IBKR para un ticker.
    Retorna lista de barras con date, open, high, low, close, volume.
    """
    app = conn_manager.app
    if app is None or not app.connected:
        logger.error("Sin conexión TWS para fetch_daily_bars")
        return None

    duration = _ibkr_duration(lookback)
    bars = app.get_historical_data(ticker, duration=duration, bar_size="1 day")

    if not bars:
        logger.warning(f"Sin datos históricos para {ticker}")
        return None

    # Filtrar barras sin precio válido
    valid = [b for b in bars if b["close"] > 0]
    logger.debug(f"{ticker}: {len(valid)} barras diarias descargadas")
    return valid


def get_latest_close(ticker: str) -> Optional[float]:
    """Retorna solo el precio de cierre más reciente."""
    closes = fetch_closes(ticker, lookback=10)
    return closes[-1] if closes else None


# ─── SCORE COMPUESTO v1.4 ────────────────────────────────────────────────────

def calc_composite_score(bars: List[Dict], period: int = RSI_PERIOD) -> Optional[Dict]:
    """
    Calcula el score compuesto de entrada v1.4 para un ticker.

    Score_entrada = RSI10_norm × (1 + Dist_MA20) × Vol_rel

    - RSI10_norm: (100 - RSI(10)) / 100   — más alto = más sobrevendido
    - Dist_MA20:  (MA20 - close) / MA20    — positivo = precio debajo de media 20d
    - Vol_rel:    volume_hoy / volume_MA20  — más alto = más volumen que lo habitual

    Requiere al menos 21 barras con datos de cierre.
    Retorna dict con score, rsi, rsi_norm, dist_ma20, vol_rel, close.
    """
    min_bars = max(period + 1, 21)
    if not bars or len(bars) < min_bars:
        return None

    closes = [b["close"] for b in bars]
    volumes = [b.get("volume", 0) for b in bars]

    # RSI(10) Wilder
    rsi = calc_rsi_wilder(closes, period)
    rsi_norm = (100.0 - rsi) / 100.0

    # MA20 del precio (últimos 20 cierres)
    ma20_price = float(np.mean(closes[-20:]))
    current_close = closes[-1]
    dist_ma20 = (ma20_price - current_close) / ma20_price if ma20_price > 0 else 0.0

    # Volumen relativo
    recent_volumes = [v for v in volumes[-20:] if v > 0]
    if recent_volumes and len(recent_volumes) >= 5:
        vol_ma20 = float(np.mean(recent_volumes))
        current_volume = volumes[-1] if volumes[-1] > 0 else vol_ma20
        vol_rel = current_volume / vol_ma20 if vol_ma20 > 0 else 1.0
    else:
        # Sin datos de volumen suficientes → Vol_rel = 1 (neutral)
        vol_rel = 1.0

    # Score compuesto
    score = rsi_norm * (1.0 + dist_ma20) * vol_rel

    return {
        "score":     round(score, 6),
        "rsi":       rsi,
        "rsi_norm":  round(rsi_norm, 4),
        "dist_ma20": round(dist_ma20, 4),
        "vol_rel":   round(vol_rel, 4),
        "close":     current_close,
    }


# ─── CÁLCULO DE SEÑAL ─────────────────────────────────────────────────────────

def compute_rsi_ranking() -> Optional[Dict]:
    """
    Calcula el score compuesto v1.4 para todas las acciones del universo.
    Retorna dict con ranking completo y la acción seleccionada.

    Returns:
        {
            "selected": "AMD",
            "selected_rsi": 18.23,
            "selected_score": 0.8234,
            "current_price": 142.50,
            "tp_price": 144.64,
            "sl_price": 141.07,
            "ranking": [
                {"ticker": "AMD", "rsi": 18.23, "score": 0.82, "close": 142.50,
                 "rsi_norm": 0.82, "dist_ma20": 0.03, "vol_rel": 1.12},
                ...
            ],
            "errors": ["SMCI: sin datos"]
        }
    """
    ranking = []
    errors  = []

    for ticker in UNIVERSE:
        try:
            bars = fetch_daily_bars(ticker)
            if bars is None or len(bars) < max(RSI_PERIOD + 1, 21):
                errors.append(f"{ticker}: datos insuficientes")
                continue

            result = calc_composite_score(bars, RSI_PERIOD)
            if result is None:
                errors.append(f"{ticker}: error calculando score")
                continue

            ranking.append({
                "ticker":   ticker,
                "rsi":      result["rsi"],
                "score":    result["score"],
                "close":    result["close"],
                "rsi_norm": result["rsi_norm"],
                "dist_ma20": result["dist_ma20"],
                "vol_rel":  result["vol_rel"],
            })
            logger.info(f"  {ticker:6s} Score={result['score']:.4f}  "
                        f"RSI={result['rsi']:6.2f}  "
                        f"Dist_MA20={result['dist_ma20']:+.4f}  "
                        f"Vol_rel={result['vol_rel']:.2f}  "
                        f"close=${result['close']:.2f}")

        except Exception as e:
            errors.append(f"{ticker}: {str(e)}")
            logger.error(f"Error calculando score para {ticker}: {e}")

    if not ranking:
        logger.error("No se pudo calcular score para ninguna acción")
        return None

    # Ordenar por score DESCENDENTE (score más alto = mejor candidato)
    ranking.sort(key=lambda x: x["score"], reverse=True)

    selected = ranking[0]
    ticker   = selected["ticker"]
    price    = selected["close"]

    tp_price = round(price * (1 + TAKE_PROFIT_PCT / 100), 2)
    sl_price = round(price * (1 - STOP_LOSS_PCT / 100), 2)

    result = {
        "selected":       ticker,
        "selected_rsi":   selected["rsi"],
        "selected_score": selected["score"],
        "current_price":  price,
        "tp_price":       tp_price,
        "sl_price":       sl_price,
        "ranking":        ranking,
        "errors":         errors,
    }

    logger.info(f"Señal del dia: {ticker} Score={selected['score']:.4f} "
                f"RSI={selected['rsi']:.2f} "
                f"@${price:.2f} TP={tp_price:.4f} SL={sl_price:.4f}")

    return result


# ─── GUARDAR SEÑAL EN BD ──────────────────────────────────────────────────────

def compute_and_save_signal(filter_passed: bool = True,
                             filter_reason: str = None,
                             spy_above_ma200: bool = True) -> Optional[Dict]:
    """
    Orquestador principal:
    1. Calcula score compuesto v1.4 + ranking
    2. Guarda en SQLite
    3. Retorna el resultado completo

    El módulo filters.py llama a esta función con filter_passed=False
    si algún filtro falla.
    """
    today = date.today().isoformat()
    logger.info(f"=== Calculando señal v1.4 para {today} ===")

    result = compute_rsi_ranking()
    if result is None:
        db.log_event("ERROR", "Señal no calculada", "No hay datos de score")
        return None

    signal_data = {
        "date":            today,
        "ticker":          result["selected"],
        "rsi_value":       result["selected_rsi"],
        "rsi_ranking":     json.dumps(result["ranking"]),
        "spy_above_ma200": 1 if spy_above_ma200 else 0,
        "filter_passed":   1 if filter_passed else 0,
        "filter_reason":   filter_reason,
        "entry_price":     result["current_price"],
        "tp_price":        result["tp_price"],
        "sl_price":        result["sl_price"],
    }

    db.save_signal(signal_data)
    logger.info(f"Señal guardada en BD: {result['selected']} "
                f"Score={result['selected_score']:.4f} RSI={result['selected_rsi']:.2f}")

    return {**result, **{
        "date":           today,
        "filter_passed":  filter_passed,
        "filter_reason":  filter_reason,
        "spy_above_ma200": spy_above_ma200,
    }}
