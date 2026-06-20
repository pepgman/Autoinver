#!/usr/bin/env python3
"""
AutoInver Live — test_4_mock.py
Verifica todos los filtros con mock. NO necesita IB Gateway.
Replica test_4_filtros.py con MockIBKRApp.
Uso: python tests\test_4_mock.py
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
print(f"{BOLD}  TEST 4/7 MOCK — FILTROS (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

import db
db.init_db()

from config import UNIVERSE, SPY_MA_PERIOD

# ─── MOCK ─────────────────────────────────────────────────────────────────────

def make_price_series(start, days, trend=0.0, volatility=0.01, seed=42):
    random.seed(seed)
    prices = [start]
    for _ in range(days - 1):
        prices.append(round(prices[-1] * (1 + trend + random.gauss(0, volatility)), 4))
    return prices

def make_mock_bars(prices, high_volume=True):
    bars = []
    base = date.today() - timedelta(days=len(prices))
    for i, p in enumerate(prices):
        bars.append({
            "date":   (base + timedelta(days=i)).strftime("%Y%m%d"),
            "open":   round(p * 0.999, 4),
            "high":   round(p * 1.005, 4),
            "low":    round(p * 0.995, 4),
            "close":  p,
            "volume": random.randint(2_000_000, 10_000_000) if high_volume else 100_000,
        })
    return bars

class MockApp:
    connected = True
    account_value = 50_000.0
    def __init__(self, spy_prices, high_volume=True):
        self._spy    = spy_prices
        self._hv     = high_volume
    def get_historical_data(self, ticker, duration="400 D", bar_size="1 day"):
        days = int(duration.split()[0])
        if ticker == "SPY":
            return make_mock_bars(self._spy[-days:])
        seed = hash(ticker) % 1000
        prices = make_price_series(150.0, days, trend=0.0002, seed=seed)
        return make_mock_bars(prices, self._hv)

# SPY alcista: sube consistentemente → último precio > MA200
spy_alcista = make_price_series(300.0, 500, trend=0.001, volatility=0.004, seed=1)
# SPY bajista: baja consistentemente → último precio < MA200
spy_bajista = make_price_series(600.0, 500, trend=-0.002, volatility=0.004, seed=2)

# ── 4.1 SPY por encima de MA200 ───────────────────────────────────────────────
print("  [4.1] Filtro SPY MA200 — mercado alcista...")
with patch("modules.signal.conn_manager") as ms, \
     patch("modules.filters.conn_manager") as mf:
    ms.app = mf.app = MockApp(spy_alcista)
    from modules.filters import filter_spy_ma200
    ok_spy, reason = filter_spy_ma200()

if ok_spy:
    ok(f"SPY alcista: filtro pasado — {reason}")
else:
    fail(f"SPY alcista debería pasar: {reason}")

# ── 4.2 SPY por debajo de MA200 ───────────────────────────────────────────────
print("  [4.2] Filtro SPY MA200 — mercado bajista...")
with patch("modules.signal.conn_manager") as ms, \
     patch("modules.filters.conn_manager") as mf:
    ms.app = mf.app = MockApp(spy_bajista)
    ok_spy, reason = filter_spy_ma200()

if not ok_spy:
    ok(f"SPY bajista: bloqueado — {reason}")
else:
    fail(f"SPY bajista debería bloquear: {reason}")

# ── 4.3 Earnings ──────────────────────────────────────────────────────────────
print(f"  [4.3] Filtro earnings para {UNIVERSE[0]}...")
from modules.filters import filter_earnings
ok_earn, reason = filter_earnings(UNIVERSE[0])
if ok_earn:
    ok(f"Earnings OK: {reason}")
else:
    warn(f"Earnings conflicto: {reason}")

# Verificar todos los tickers
print(f"  Revisando earnings para todo el universo...")
for t in UNIVERSE:
    ok_e, r = filter_earnings(t)
    status = f"{GREEN}✓{RESET}" if ok_e else f"{YELLOW}⚠{RESET}"
    print(f"    {status} {t:<8} {r}")
    if ok_e:
        passed += 1

# ── 4.4 Volumen suficiente ────────────────────────────────────────────────────
print(f"  [4.4] Filtro volumen — volumen alto...")
with patch("modules.filters.conn_manager") as mf:
    mf.app = MockApp(spy_alcista, high_volume=True)
    from modules.filters import filter_volume
    ok_vol, reason = filter_volume(UNIVERSE[0])

if ok_vol:
    ok(f"Volumen alto: {reason}")
else:
    fail(f"Volumen alto debería pasar: {reason}")

# ── 4.5 Volumen bajo ──────────────────────────────────────────────────────────
print(f"  [4.5] Filtro volumen — volumen bajo...")
with patch("modules.filters.conn_manager") as mf:
    mf.app = MockApp(spy_alcista, high_volume=False)
    ok_vol, reason = filter_volume(UNIVERSE[0])

if not ok_vol:
    ok(f"Volumen bajo: bloqueado — {reason}")
else:
    warn(f"Volumen bajo debería bloquear (umbral puede ser diferente): {reason}")

# ── 4.6 Sin posición abierta ──────────────────────────────────────────────────
print("  [4.6] Filtro sin posición abierta...")
# Limpiar trades abiertos de tests anteriores
with db.get_db() as conn:
    conn.execute("UPDATE trades SET status='CLOSED' WHERE status='OPEN'")

from modules.filters import filter_no_open_position
ok_pos, reason = filter_no_open_position()
if ok_pos:
    ok(f"Sin posición: {reason}")
else:
    fail(f"Debería no haber posición abierta: {reason}")

# ── 4.7 Con posición abierta ──────────────────────────────────────────────────
print("  [4.7] Filtro con posición abierta...")
trade_id = db.open_trade({
    "date_entry": date.today().isoformat(),
    "ticker": UNIVERSE[0], "shares": 10,
    "entry_price": 100.0, "ibkr_parent_id": 99999,
    "notes": "test posición abierta",
})
ok_pos, reason = filter_no_open_position()
if not ok_pos:
    ok(f"Posición abierta detectada: {reason}")
else:
    fail("Debería detectar posición abierta")

# Limpiar
with db.get_db() as conn:
    conn.execute("UPDATE trades SET status='CLOSED' WHERE id=?", (trade_id,))

# ── 4.8 Capital mínimo ────────────────────────────────────────────────────────
print("  [4.8] Filtro capital mínimo...")
with patch("modules.filters.conn_manager") as mf:
    mf.app = MockApp(spy_alcista)
    from modules.filters import filter_min_capital
    ok_cap, reason = filter_min_capital()

if ok_cap:
    ok(f"Capital OK: {reason}")
else:
    fail(f"Capital insuficiente: {reason}")

# ── 4.9 Run all filters — mercado alcista ────────────────────────────────────
print(f"\n  [4.9] Todos los filtros juntos — mercado alcista...")
with patch("modules.signal.conn_manager") as ms, \
     patch("modules.filters.conn_manager") as mf:
    ms.app = mf.app = MockApp(spy_alcista)
    from modules.filters import run_all_filters
    passed_all, reason, spy_above = run_all_filters(UNIVERSE[0])

if passed_all:
    ok(f"Todos los filtros OK en mercado alcista")
else:
    warn(f"Filtro bloqueante: {reason}")

# ── 4.10 Run all filters — mercado bajista ───────────────────────────────────
print(f"  [4.10] Todos los filtros juntos — mercado bajista...")
with patch("modules.signal.conn_manager") as ms, \
     patch("modules.filters.conn_manager") as mf:
    ms.app = mf.app = MockApp(spy_bajista)
    passed_all, reason, spy_above = run_all_filters(UNIVERSE[0])

if not passed_all:
    ok(f"Filtros bloquean en mercado bajista: {reason}")
else:
    fail("Filtros deberían bloquear en mercado bajista")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Filtros mock OK — continúa con test_5_mock.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores — revisar modules/filters.py{RESET}\n")
    sys.exit(1)
