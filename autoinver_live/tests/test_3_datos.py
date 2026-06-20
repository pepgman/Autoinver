#!/usr/bin/env python3
"""
AutoInver Live — test_3_datos.py
Verifica la descarga de datos históricos de IBKR para todas las acciones.
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_3_datos.py
"""

import sys
import time
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")

# ─── TESTS ────────────────────────────────────────────────────────────────────

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 3/7 — DESCARGA DE DATOS HISTÓRICOS{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Necesita IB Gateway abierto en modo paper.\n")

from modules.connection import conn_manager
from config import UNIVERSE, RSI_LOOKBACK, RSI_PERIOD

# Conectar
print("  Conectando a IB Gateway...")
app = conn_manager.connect()
if app is None:
    fail("Sin conexión — ejecuta test_2_conexion.py primero")
    sys.exit(1)
ok("Conectado")
time.sleep(2)

# ── 3.1 Descarga SPY (necesario para filtro MA200) ────────────────────────────
print("\n  [3.1] Descargando datos de SPY...")
from modules.signal import fetch_closes

closes_spy = fetch_closes("SPY", lookback=220)
if closes_spy and len(closes_spy) >= 200:
    ok(f"SPY: {len(closes_spy)} cierres descargados")
    ok(f"SPY último cierre: ${closes_spy[-1]:.2f}")
    import numpy as np
    ma200 = np.mean(closes_spy[-200:])
    above = closes_spy[-1] > ma200
    ok(f"SPY MA200 = ${ma200:.2f} → {'por encima ✓' if above else 'por debajo ✗'}")
else:
    fail(f"SPY: datos insuficientes ({len(closes_spy) if closes_spy else 0} cierres)")

# ── 3.2 Descarga de cada acción del universo ──────────────────────────────────
print(f"\n  [3.2] Descargando datos de las {len(UNIVERSE)} acciones del universo...")
print(f"  {'Ticker':<8} {'Cierres':>8} {'Último $':>10} {'Estado'}")
print(f"  {'─'*40}")

resultados = {}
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

# ── 3.3 Verificar suficientes datos para RSI estable ─────────────────────────
print(f"\n  [3.3] Verificando datos suficientes para RSI({RSI_PERIOD}) estable...")
minimo_recomendado = RSI_PERIOD * 10  # al menos 10x el período
for ticker, closes in resultados.items():
    if len(closes) >= minimo_recomendado:
        ok(f"{ticker}: {len(closes)} cierres ≥ {minimo_recomendado} mínimo recomendado")
    else:
        warn(f"{ticker}: {len(closes)} cierres < {minimo_recomendado} recomendado (RSI puede ser inestable)")

# ── 3.4 Verificar que los precios son razonables ──────────────────────────────
print(f"\n  [3.4] Verificando integridad de precios...")
for ticker, closes in resultados.items():
    # No debe haber precios negativos ni ceros
    invalidos = [c for c in closes if c <= 0]
    if invalidos:
        fail(f"{ticker}: {len(invalidos)} precios inválidos (≤0)")
    else:
        ok(f"{ticker}: todos los precios válidos (>0)")

    # No debe haber saltos de más del 50% entre días consecutivos
    import numpy as np
    cambios = [abs(closes[i]/closes[i-1]-1) for i in range(1, len(closes))]
    max_cambio = max(cambios) if cambios else 0
    if max_cambio > 0.5:
        warn(f"{ticker}: salto máximo entre días = {max_cambio*100:.1f}% (posible split/dato erróneo)")
    else:
        ok(f"{ticker}: variación máxima entre días = {max_cambio*100:.1f}% (normal)")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Datos OK — continúa con test_4_filtros.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Problemas con datos — revisar universe en config.py{RESET}\n")
    sys.exit(1)
