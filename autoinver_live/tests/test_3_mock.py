#!/usr/bin/env python3
"""
AutoInver Live — test_3_mock.py
Verifica la descarga y procesamiento de datos con mock. NO necesita IB Gateway.
Replica test_3_datos.py con MockIBKRApp.
Uso: python tests\test_3_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import random
import numpy as np
from datetime import date, timedelta
from unittest.mock import patch

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 3/7 MOCK — DATOS HISTÓRICOS (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

from config import UNIVERSE, RSI_PERIOD, RSI_LOOKBACK, SPY_MA_PERIOD

# ─── MOCK ─────────────────────────────────────────────────────────────────────

def make_price_series(start, days, trend=0.0, volatility=0.015, seed=42):
    random.seed(seed)
    prices = [start]
    for _ in range(days - 1):
        prices.append(round(prices[-1] * (1 + trend + random.gauss(0, volatility)), 4))
    return prices

def make_mock_bars(prices):
    bars = []
    base = date.today() - timedelta(days=len(prices))
    for i, p in enumerate(prices):
        bars.append({
            "date":   (base + timedelta(days=i)).strftime("%Y%m%d"),
            "open":   round(p * 0.999, 4),
            "high":   round(p * 1.005, 4),
            "low":    round(p * 0.995, 4),
            "close":  p,
            "volume": random.randint(1_000_000, 10_000_000),
        })
    return bars

class MockApp:
    connected = True
    def get_historical_data(self, ticker, duration="400 D", bar_size="1 day"):
        days = int(duration.split()[0])
        seed = hash(ticker) % 1000
        if ticker == "SPY":
            prices = make_price_series(480.0, days, trend=0.0003, volatility=0.008, seed=seed)
        else:
            prices = make_price_series(100.0 + seed, days, trend=0.0002, volatility=0.015, seed=seed)
        return make_mock_bars(prices)

mock_app = MockApp()

# ── 3.1 Descarga SPY ──────────────────────────────────────────────────────────
print("  [3.1] Descargando datos de SPY mock...")
with patch("modules.signal.conn_manager") as mc:
    mc.app = mock_app
    from modules.signal import fetch_closes, fetch_daily_bars
    closes_spy = fetch_closes("SPY", lookback=SPY_MA_PERIOD + 20)

if closes_spy and len(closes_spy) >= SPY_MA_PERIOD:
    ok(f"SPY: {len(closes_spy)} cierres")
    ma200 = np.mean(closes_spy[-SPY_MA_PERIOD:])
    above = closes_spy[-1] > ma200
    ok(f"SPY último=${closes_spy[-1]:.2f} MA200=${ma200:.2f} → {'encima' if above else 'debajo'}")
else:
    fail(f"SPY datos insuficientes: {len(closes_spy) if closes_spy else 0}")

# ── 3.2 Descarga universo completo ────────────────────────────────────────────
print(f"\n  [3.2] Descargando datos de las {len(UNIVERSE)} acciones...")
print(f"  {'Ticker':<8} {'Cierres':>8} {'Último $':>10} {'Estado'}")
print(f"  {'─'*40}")

resultados = {}
with patch("modules.signal.conn_manager") as mc:
    mc.app = mock_app
    for ticker in UNIVERSE:
        closes = fetch_closes(ticker, lookback=RSI_LOOKBACK)
        if closes and len(closes) >= RSI_PERIOD + 1:
            resultados[ticker] = closes
            print(f"  {ticker:<8} {len(closes):>8} {closes[-1]:>10.2f}  {GREEN}✓{RESET}")
            passed += 1
        else:
            n = len(closes) if closes else 0
            print(f"  {ticker:<8} {n:>8} {'—':>10}  {RED}✗ FALLO{RESET}")
            failed += 1

# ── 3.3 Datos suficientes para RSI estable ────────────────────────────────────
print(f"\n  [3.3] Verificando datos suficientes para RSI({RSI_PERIOD}) estable...")
minimo = RSI_PERIOD * 10
for ticker, closes in resultados.items():
    if len(closes) >= minimo:
        ok(f"{ticker}: {len(closes)} cierres ≥ {minimo} mínimo")
    else:
        warn(f"{ticker}: {len(closes)} cierres < {minimo} recomendado")

# ── 3.4 Integridad de precios ─────────────────────────────────────────────────
print(f"\n  [3.4] Verificando integridad de precios...")
for ticker, closes in resultados.items():
    invalidos = [c for c in closes if c <= 0]
    if invalidos:
        fail(f"{ticker}: {len(invalidos)} precios inválidos (≤0)")
    else:
        ok(f"{ticker}: todos los precios válidos (>0)")

    cambios = [abs(closes[i]/closes[i-1]-1) for i in range(1, len(closes))]
    max_cambio = max(cambios) if cambios else 0
    if max_cambio > 0.5:
        warn(f"{ticker}: salto máximo = {max_cambio*100:.1f}% — revisar")
    else:
        ok(f"{ticker}: variación máxima = {max_cambio*100:.2f}% (normal)")

# ── 3.5 fetch_daily_bars retorna OHLCV completo ──────────────────────────────
print(f"\n  [3.5] Verificando fetch_daily_bars (OHLCV completo)...")
with patch("modules.signal.conn_manager") as mc:
    mc.app = mock_app
    bars = fetch_daily_bars(UNIVERSE[0], lookback=50)

if bars and len(bars) > 20:
    ok(f"{UNIVERSE[0]}: {len(bars)} barras OHLCV descargadas")
    b = bars[-1]
    has_ohlcv = all(k in b for k in ["open", "high", "low", "close", "volume"])
    if has_ohlcv:
        ok(f"Barra tiene OHLCV: O={b['open']:.2f} H={b['high']:.2f} "
           f"L={b['low']:.2f} C={b['close']:.2f} V={b['volume']}")
    else:
        fail(f"Barra incompleta: {b}")
    if b["volume"] > 0:
        ok(f"Volumen presente y > 0: {b['volume']}")
    else:
        warn(f"Volumen = 0 en la última barra")
else:
    fail(f"fetch_daily_bars falló: {len(bars) if bars else 0} barras")

# ── 3.6 Score compuesto v1.4 con datos mock ──────────────────────────────────
print(f"\n  [3.6] Calculando score compuesto v1.4 con datos mock...")
with patch("modules.signal.conn_manager") as mc:
    mc.app = mock_app
    from modules.signal import calc_composite_score
    bars_full = fetch_daily_bars(UNIVERSE[0], lookback=RSI_LOOKBACK)

if bars_full and len(bars_full) >= 21:
    score_result = calc_composite_score(bars_full)
    if score_result:
        ok(f"Score={score_result['score']:.4f} RSI={score_result['rsi']:.2f} "
           f"Dist_MA20={score_result['dist_ma20']:+.4f} Vol_rel={score_result['vol_rel']:.2f}")
        if 0 <= score_result['rsi'] <= 100:
            ok(f"RSI en rango válido [0, 100]")
        else:
            fail(f"RSI fuera de rango: {score_result['rsi']}")
        if score_result['vol_rel'] > 0:
            ok(f"Vol_rel > 0: {score_result['vol_rel']:.2f}")
        else:
            fail(f"Vol_rel debería ser > 0: {score_result['vol_rel']}")
    else:
        fail("calc_composite_score retornó None")
else:
    fail(f"Datos insuficientes para score: {len(bars_full) if bars_full else 0}")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Datos mock OK — continúa con test_4_mock.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores — revisar modules/signal.py{RESET}\n")
    sys.exit(1)
