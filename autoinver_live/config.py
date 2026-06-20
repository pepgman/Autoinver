# =============================================================================
# AutoInver Live — config.py
# Parámetros globales del sistema. Edita aquí para cambiar comportamiento.
# =============================================================================

from dataclasses import dataclass, field
from typing import List

# ─── MODO DE OPERACIÓN ────────────────────────────────────────────────────────
PAPER_MODE = True          # True → puerto 7497 (paper) | False → 7496 (real)
TWS_HOST   = "127.0.0.1"
TWS_PORT   = 4002 if PAPER_MODE else 7496
TWS_CLIENT_ID = 42         # ID único para este cliente IB API
TWS_ACCOUNT_ID = "DUP444808"  # Account ID de IB Gateway (paper)

# ─── UNIVERSO DE ACCIONES ─────────────────────────────────────────────────────
# 7 acciones S&P500 de alta beta y alta reversión media
# Ajusta este universo con los resultados de tu backtest
UNIVERSE: List[str] = [
    "AMD",   # Advanced Micro Devices  — beta ~1.8, alta reversión
    "LYFT",  # Lyft
    "CELH",  # Celsius
    "IONQ",  # IonQ
    "ZM",    # Zoom
    "CRWD",  # CrowdStrike
    "NU",    # Nu Holdings     
]

# ─── PARÁMETROS DE SEÑAL ──────────────────────────────────────────────────────
RSI_PERIOD   = 10          # Período RSI Wilder
RSI_LOOKBACK = 400         # Días de historia para calcular RSI estable
SPY_MA_PERIOD = 200        # Período MA para filtro de tendencia SPY

# ─── PARÁMETROS DE EJECUCIÓN ──────────────────────────────────────────────────
TAKE_PROFIT_PCT = 4.6     # % de ganancia para TP (e.g. 1.5 → +1.5%)
STOP_LOSS_PCT   = 0.1      # % de pérdida para SL  (e.g. 1.0 → -1.0%)
CAPITAL_PCT     = 1.0      # Fracción del capital disponible por operación (1.0 = 100%)
MIN_TRADE_CAPITAL = 1000   # Capital mínimo en USD para abrir posición
FIXED_CAPITAL = 10_000     # USD fijos por operación (0 = usar CAPITAL_PCT)

# ─── HORARIO DE MERCADO (Eastern Time) ───────────────────────────────────────
MARKET_OPEN_ET  = "09:30"
MARKET_CLOSE_ET = "16:00"
SIGNAL_TIME_ET  = "15:50"  # Hora de cálculo de señal
ORDER_TIME_ET   = "15:55"  # Hora de envío de orden MOC
CHECK_FILL_ET   = "16:05"  # Verificación de ejecución post-cierre
EOD_CLOSE_ET    = "15:55"  # Cierre forzado MOC SELL si bracket no ejecutado (D+1)

# ─── RISK MANAGEMENT ──────────────────────────────────────────────────────────
MAX_DAILY_LOSS_PCT  = 3.0  # % pérdida máxima diaria → detener operativa
MAX_WEEKLY_LOSS_PCT = 6.0  # % pérdida máxima semanal → detener operativa
MAX_CONSECUTIVE_LOSSES = 5 # Nº de pérdidas consecutivas → alerta

# ─── FILTROS (activar/desactivar) ─────────────────────────────────────────────
FILTER_SPY_MA200      = False  # Desactivado — datos muestran que perjudica rentabilidad
FILTER_EARNINGS       = True   # No operar día antes/después de earnings
FILTER_MIN_VOLUME     = False  # Desactivado — IBKR paper da volúmenes reducidos
MIN_VOLUME_THRESHOLD  = 1_000_000  # Volumen mínimo medio 20 días

# ─── PERSISTENCIA ─────────────────────────────────────────────────────────────
DB_PATH      = "autoinver.db"
LOG_PATH     = "autoinver.log"
LOG_LEVEL    = "INFO"       # DEBUG | INFO | WARNING | ERROR

# ─── API SERVER ───────────────────────────────────────────────────────────────
API_HOST = "0.0.0.0"
API_PORT = 5000

# ─── RECONEXIÓN TWS ───────────────────────────────────────────────────────────
RECONNECT_DELAY_BASE = 5    # Segundos iniciales de espera
RECONNECT_DELAY_MAX  = 120  # Máximo backoff exponencial
RECONNECT_MAX_RETRIES = 20  # Intentos máximos antes de alerta
