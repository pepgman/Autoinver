# =============================================================================
# Connors Live — config.py
# RSI(2) Connors mean-reversion strategy on ETFs.
# =============================================================================

from typing import List

# ─── MODO DE OPERACIÓN ────────────────────────────────────────────────────────
PAPER_MODE = True
TWS_HOST = "127.0.0.1"
TWS_PORT = 4002
TWS_CLIENT_ID = 44          # 42=autoinver_live, 43=data server, 44=connors_live
TWS_ACCOUNT_ID = "DUP444808"

# ─── UNIVERSO DE ETFs ─────────────────────────────────────────────────────────
UNIVERSE: List[str] = [
    "SPY", "QQQ", "DIA", "IWM", "MDY", "RSP",
    "XLF", "XLK", "XLE", "XLV", "XLI", "XLU",
    "XLP", "XLY", "XLB", "SMH", "XBI", "KRE",
    "XRT", "XHB", "IYR", "VNQ",
]

# ─── PARÁMETROS DE ESTRATEGIA ────────────────────────────────────────────────
RSI_PERIOD = 2              # RSI Wilder período 2
RSI_ENTRY_THRESHOLD = 10    # Comprar si RSI < 10
RSI_EXIT_THRESHOLD = 70     # Vender si RSI > 70
MAX_DAYS_HELD = 10          # Cierre forzado tras 10 días
MAX_POSITIONS = 2           # Máximo 2 posiciones simultáneas
INITIAL_CAPITAL = 10_000    # Capital inicial USD

# ─── DATOS ────────────────────────────────────────────────────────────────────
RSI_LOOKBACK_DAYS = 15      # Días de historia para calcular RSI(2) estable
POLYGON_API_KEY = "TU_API_KEY_AQUI"  # Polygon.io / Massive API key

# ─── HORARIO DE MERCADO (Eastern Time) ───────────────────────────────────────
EXIT_EVAL_TIME_ET = "15:45"    # Evaluar salidas
ENTRY_EVAL_TIME_ET = "15:50"   # Evaluar entradas
CHECK_FILL_ET = "16:05"        # Verificar fills
MORNING_CHECK_ET = "09:35"     # Morning reconciliation

# ─── PERSISTENCIA ─────────────────────────────────────────────────────────────
DB_PATH = "connors_live.db"
LOG_PATH = "connors_live.log"
LOG_LEVEL = "INFO"

# ─── API SERVER ───────────────────────────────────────────────────────────────
API_HOST = "0.0.0.0"
API_PORT = 5004

# ─── RECONEXIÓN TWS ──────────────────────────────────────────────────────────
RECONNECT_DELAY_BASE = 5
RECONNECT_DELAY_MAX = 120
RECONNECT_MAX_RETRIES = 20
