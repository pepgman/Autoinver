#!/usr/bin/env python3
"""
AutoInver Live — test_7_flujo.py
Simula un día completo de trading sin enviar órdenes reales.
Verifica también el dashboard si main.py está corriendo.
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_7_flujo.py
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
def step(msg): print(f"\n  {BOLD}[{msg}]{RESET}")

# ─── TESTS ────────────────────────────────────────────────────────────────────

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 7/7 — FLUJO COMPLETO + DASHBOARD{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Simula un día completo sin enviar órdenes reales.\n")

# Conectar
print("  Conectando a IB Gateway...")
from modules.connection import conn_manager
app = conn_manager.connect()
if app is None:
    fail("Sin conexión a IB Gateway")
    sys.exit(1)
ok("Conectado")
time.sleep(2)

import db
from datetime import date

db.init_db()
ok("Base de datos inicializada")

# ── PASO 1: Calcular señal ────────────────────────────────────────────────────
step("PASO 1/6 — Calcular señal (15:50 ET)")

from modules.signal import compute_and_save_signal
from modules.filters import run_all_filters

result = compute_and_save_signal()
if result:
    ok(f"Señal calculada: {result['selected']} Score={result['selected_score']:.4f} RSI={result['selected_rsi']:.2f}")
    ok(f"Precio ref: ${result['current_price']:.2f}")
    ok(f"TP: ${result['tp_price']:.4f} | SL: ${result['sl_price']:.4f}")
else:
    fail("No se pudo calcular señal")
    conn_manager.disconnect()
    sys.exit(1)

ticker = result['selected']

# ── PASO 2: Filtros ───────────────────────────────────────────────────────────
step("PASO 2/6 — Ejecutar filtros")

passed_filters, reason, spy_above = run_all_filters(ticker)
if passed_filters:
    ok(f"Todos los filtros OK → se operaría {ticker}")
else:
    warn(f"Filtros NO pasados: {reason}")
    warn("Continuamos la simulación igualmente para verificar el flujo completo")

# ── PASO 3: Calcular orden (sin enviar) ───────────────────────────────────────
step("PASO 3/6 — Calcular orden (15:55 ET) — SIN ENVIAR")

from modules.execution import calc_shares
capital = app.account_value if app.account_value > 0 else 10000
shares  = calc_shares(capital, result['current_price'])
coste   = shares * result['current_price']

if shares > 0:
    ok(f"Orden calculada: BUY {shares} {ticker} MOC @${result['current_price']:.2f}")
    ok(f"Coste: ${coste:,.2f} de ${capital:,.2f} disponibles")
    ok(f"NO enviada — es una simulación")
else:
    fail(f"Shares = 0")
    conn_manager.disconnect()
    sys.exit(1)

# ── PASO 4: Simular ejecución MOC + apertura trade ────────────────────────────
step("PASO 4/6 — Simular ejecución MOC (16:05 ET)")

fill_price = result['current_price'] * 1.001  # simular pequeño slippage
from config import TAKE_PROFIT_PCT, STOP_LOSS_PCT
real_tp = round(fill_price * (1 + TAKE_PROFIT_PCT / 100), 4)
real_sl = round(fill_price * (1 - STOP_LOSS_PCT / 100), 4)

trade_id = db.open_trade({
    "date_entry":     date.today().isoformat(),
    "ticker":         ticker,
    "shares":         shares,
    "entry_price":    fill_price,
    "ibkr_parent_id": 88888,
    "notes":          f"SIMULACIÓN — fill_price={fill_price:.4f}",
})

db.set_state("today_trade_id",   str(trade_id))
db.set_state("today_fill_price", str(fill_price))
db.set_state("today_real_tp",    str(real_tp))
db.set_state("today_real_sl",    str(real_sl))
db.set_state("today_ticker",     ticker)
db.set_state("today_shares",     str(shares))

ok(f"MOC simulada: fill @${fill_price:.4f} (slippage +0.1%)")
ok(f"Trade abierto en BD: id={trade_id}")
ok(f"TP real: ${real_tp:.4f} | SL real: ${real_sl:.4f}")

# ── PASO 5: Simular tres escenarios de salida ─────────────────────────────────
step("PASO 5/6 — Simular escenarios de salida (D+1)")

# 5a: TP
print(f"\n  Escenario A — Precio sube hasta TP (${real_tp:.4f}):")
trade_tp = db.open_trade({
    "date_entry": date.today().isoformat(), "ticker": ticker,
    "shares": shares, "entry_price": fill_price,
    "ibkr_parent_id": 88881, "notes": "SIMULACIÓN escenario TP",
})
pnl_tp = db.close_trade(trade_tp, real_tp, "TP")
ok(f"  TP ejecutado: +${pnl_tp['pnl_gross']:.2f} ({pnl_tp['pnl_pct']:+.2f}%)")

# 5b: SL
print(f"\n  Escenario B — Precio baja hasta SL (${real_sl:.4f}):")
trade_sl = db.open_trade({
    "date_entry": date.today().isoformat(), "ticker": ticker,
    "shares": shares, "entry_price": fill_price,
    "ibkr_parent_id": 88882, "notes": "SIMULACIÓN escenario SL",
})
pnl_sl = db.close_trade(trade_sl, real_sl, "SL")
ok(f"  SL ejecutado: ${pnl_sl['pnl_gross']:.2f} ({pnl_sl['pnl_pct']:+.2f}%)")

# 5c: EOD
print(f"\n  Escenario C — Sin TP ni SL → cierre EOD (${fill_price:.4f}):")
trade_eod = db.open_trade({
    "date_entry": date.today().isoformat(), "ticker": ticker,
    "shares": shares, "entry_price": fill_price,
    "ibkr_parent_id": 88883, "notes": "SIMULACIÓN escenario EOD",
})
eod_price = fill_price * 1.002  # cierra ligeramente arriba
pnl_eod = db.close_trade(trade_eod, eod_price, "EOD")
ok(f"  EOD ejecutado: +${pnl_eod['pnl_gross']:.2f} ({pnl_eod['pnl_pct']:+.2f}%)")

# Cerrar el trade principal de simulación
db.close_trade(trade_id, real_tp, "TP")

# ── PASO 6: Verificar estadísticas y dashboard ────────────────────────────────
step("PASO 6/6 — Verificar estadísticas y dashboard")

stats = db.get_stats()
ok(f"Trades en BD: {stats['total_trades']}")
ok(f"Win rate: {stats['win_rate']}%")
ok(f"P&L total: ${stats['total_pnl']:.2f}")

# Risk check
from modules.risk import get_risk_status
risk = get_risk_status()
if not risk['halted']:
    ok(f"Risk OK: diario={risk['daily_pnl_pct']}% semanal={risk['weekly_pnl_pct']}%")
else:
    warn(f"Risk halted: {risk['halt_reason']}")

# Dashboard check
print(f"\n  Verificando dashboard...")
try:
    import requests
    from config import API_PORT
    r = requests.get(f"http://localhost:{API_PORT}/api/status", timeout=3)
    if r.status_code == 200:
        ok(f"API server respondiendo en puerto {API_PORT}")
        ok("Dashboard disponible en dashboard/index.html")
    else:
        warn(f"API server devuelve {r.status_code}")
except Exception:
    warn("API server no está corriendo")
    warn("Para ver el dashboard: ejecuta 'python main.py' en otra terminal")
    warn("Luego abre dashboard/index.html en el navegador")

# Log de eventos
eventos = db.get_recent_events(5)
ok(f"{len(eventos)} eventos registrados en BD")

# ─── RESULTADO FINAL ──────────────────────────────────────────────────────────
print(f"\n{BOLD}{'═'*50}{RESET}")
print(f"{BOLD}  RESULTADO FINAL — TEST 7/7{RESET}")
print(f"{'═'*50}")
print(f"  {GREEN}✓ Pasados:  {passed}{RESET}")
print(f"  {RED}✗ Fallados: {failed}{RESET}")
print(f"{'═'*50}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ TODOS LOS TESTS PASADOS{RESET}")
    print(f"  {GREEN}{BOLD}✓ Sistema listo para operar en paper el lunes{RESET}\n")
    print(f"  Recuerda:")
    print(f"    1. IB Gateway abierto en modo paper")
    print(f"    2. python main.py corriendo en CMD")
    print(f"    3. dashboard/index.html abierto en el navegador")
    print(f"    4. Definir las 7 acciones en config.py\n")
else:
    print(f"\n  {RED}{BOLD}✗ Hay errores — revisar antes de operar{RESET}\n")
    sys.exit(1)
