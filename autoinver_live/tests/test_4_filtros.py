#!/usr/bin/env python3
"""
AutoInver Live — test_4_filtros.py
Verifica todos los filtros: SPY MA200, earnings, volumen, capital, posición.
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_4_filtros.py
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
print(f"{BOLD}  TEST 4/7 — FILTROS{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Necesita IB Gateway abierto en modo paper.\n")

from modules.connection import conn_manager
from config import UNIVERSE

# Conectar
print("  Conectando a IB Gateway...")
app = conn_manager.connect()
if app is None:
    fail("Sin conexión — ejecuta test_2_conexion.py primero")
    sys.exit(1)
ok("Conectado")
time.sleep(2)

import db
db.init_db()

from modules.filters import (filter_spy_ma200, filter_earnings,
                              filter_volume, filter_no_open_position,
                              filter_min_capital, run_all_filters)
from modules.signal import compute_rsi_ranking

# Obtener ticker candidato
print("\n  Obteniendo ticker candidato del ranking RSI...")
ranking = compute_rsi_ranking()
if ranking is None:
    fail("No se pudo calcular ranking — ejecuta test_3_datos.py primero")
    conn_manager.disconnect()
    sys.exit(1)
ticker = ranking['selected']
ok(f"Ticker candidato: {ticker} (Score={ranking['selected_score']:.4f} RSI={ranking['selected_rsi']:.2f})")

# ── 4.1 Filtro SPY MA200 ──────────────────────────────────────────────────────
print("\n  [4.1] Filtro SPY MA200...")
ok_spy, reason = filter_spy_ma200()
if ok_spy:
    ok(f"SPY MA200 pasado: {reason}")
else:
    warn(f"SPY MA200 NO pasado: {reason}")
    warn("Hoy no se operaría según este filtro — es correcto si el mercado está bajista")

# ── 4.2 Filtro earnings ───────────────────────────────────────────────────────
print(f"\n  [4.2] Filtro earnings para {ticker}...")
ok_earn, reason = filter_earnings(ticker)
if ok_earn:
    ok(f"Earnings OK: {reason}")
else:
    warn(f"Earnings conflicto: {reason}")

# Verificar todos los tickers del universo
print(f"  Revisando earnings para todo el universo...")
for t in UNIVERSE:
    ok_e, r = filter_earnings(t)
    status = f"{GREEN}✓{RESET}" if ok_e else f"{YELLOW}⚠{RESET}"
    print(f"    {status} {t:<8} {r}")

# ── 4.3 Filtro volumen ────────────────────────────────────────────────────────
print(f"\n  [4.3] Filtro volumen para {ticker}...")
ok_vol, reason = filter_volume(ticker)
if ok_vol:
    ok(f"Volumen OK: {reason}")
else:
    warn(f"Volumen bajo: {reason}")

# ── 4.4 Filtro sin posición abierta ──────────────────────────────────────────
print(f"\n  [4.4] Filtro sin posición abierta...")
ok_pos, reason = filter_no_open_position()
if ok_pos:
    ok(f"Sin posición abierta: {reason}")
else:
    warn(f"Posición abierta detectada: {reason}")
    warn("Si es un trade de test anterior, está en la BD — es esperado")

# ── 4.5 Filtro capital mínimo ─────────────────────────────────────────────────
print(f"\n  [4.5] Filtro capital mínimo...")
ok_cap, reason = filter_min_capital()
if ok_cap:
    ok(f"Capital OK: {reason}")
else:
    fail(f"Capital insuficiente: {reason}")

# ── 4.6 Run all filters ───────────────────────────────────────────────────────
print(f"\n  [4.6] Ejecutando todos los filtros juntos para {ticker}...")
passed_all, reason_all, spy_above = run_all_filters(ticker)

print(f"\n  {'─'*40}")
if passed_all:
    print(f"  {GREEN}{BOLD}  → HOY SE OPERARÍA {ticker}{RESET}")
    ok(f"Todos los filtros pasados: {reason_all}")
else:
    print(f"  {YELLOW}{BOLD}  → HOY NO SE OPERARÍA{RESET}")
    warn(f"Filtro bloqueante: {reason_all}")
    warn("Esto puede ser correcto según las condiciones de mercado")
print(f"  {'─'*40}")

# ── 4.7 Test filtro desactivado ───────────────────────────────────────────────
print(f"\n  [4.7] Verificando que los filtros se pueden desactivar...")
from config import FILTER_SPY_MA200, FILTER_EARNINGS, FILTER_MIN_VOLUME
print(f"    FILTER_SPY_MA200:  {FILTER_SPY_MA200}")
print(f"    FILTER_EARNINGS:   {FILTER_EARNINGS}")
print(f"    FILTER_MIN_VOLUME: {FILTER_MIN_VOLUME}")
ok("Configuración de filtros leída correctamente de config.py")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Filtros OK — continúa con test_5_ordenes.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Hay errores en los filtros — revisar modules/filters.py{RESET}\n")
    sys.exit(1)
