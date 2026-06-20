#!/usr/bin/env python3
"""
AutoInver Live — test_5_ordenes.py
Envía una orden MOC real a IBKR paper (pide confirmación antes).
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_5_ordenes.py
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
print(f"{BOLD}  TEST 5/7 — ENVÍO DE ORDEN A IBKR PAPER{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Necesita IB Gateway abierto en modo paper.")
print(f"  {YELLOW}Te pedirá confirmación antes de enviar cualquier orden.{RESET}\n")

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

from modules.signal import compute_rsi_ranking
from modules.execution import calc_shares

# Obtener señal
print("\n  Obteniendo señal del día...")
ranking = compute_rsi_ranking()
if ranking is None:
    fail("No se pudo calcular ranking")
    conn_manager.disconnect()
    sys.exit(1)

ticker   = ranking['selected']
price    = ranking['current_price']
tp_price = ranking['tp_price']
sl_price = ranking['sl_price']
capital  = app.account_value if app.account_value > 0 else 10000

ok(f"Ticker: {ticker} | Score: {ranking['selected_score']:.4f} | RSI: {ranking['selected_rsi']:.2f} | Precio: ${price:.2f}")

# ── 5.1 Cálculo de shares ─────────────────────────────────────────────────────
print("\n  [5.1] Cálculo de shares...")
shares = calc_shares(capital, price)
coste  = shares * price

if shares > 0:
    ok(f"Shares: {shares} × ${price:.2f} = ${coste:,.2f}")
    ok(f"TP calculado: ${tp_price:.4f}")
    ok(f"SL calculado: ${sl_price:.4f}")
else:
    fail(f"Shares = 0 (capital=${capital:.2f} precio=${price:.2f})")
    conn_manager.disconnect()
    sys.exit(1)

# ── 5.2 Verificar contrato ────────────────────────────────────────────────────
print(f"\n  [5.2] Verificando contrato para {ticker}...")
from modules.connection import make_stock_contract
contract = make_stock_contract(ticker)
ok(f"Contrato: {contract.symbol} {contract.secType} {contract.exchange} {contract.currency}")
if hasattr(contract, 'primaryExch') and contract.primaryExch:
    ok(f"Exchange primario: {contract.primaryExch}")
else:
    ok(f"Sin exchange primario específico (usa SMART routing)")

# ── 5.3 Envío de orden (con confirmación) ────────────────────────────────────
print(f"\n  [5.3] Envío de orden bracket MOC a IBKR paper...")
print(f"\n  {YELLOW}{'─'*40}{RESET}")
print(f"  {YELLOW}  RESUMEN DE LA ORDEN DE TEST:{RESET}")
print(f"  {YELLOW}  Acción:  BUY {shares} {ticker}{RESET}")
print(f"  {YELLOW}  Tipo:    MOC (Market On Close){RESET}")
print(f"  {YELLOW}  TP:      ${tp_price:.4f} (+{(tp_price/price-1)*100:.1f}%){RESET}")
print(f"  {YELLOW}  SL:      ${sl_price:.4f} (-{(1-sl_price/price)*100:.1f}%){RESET}")
print(f"  {YELLOW}  Coste:   ~${coste:,.2f}{RESET}")
print(f"  {YELLOW}  Cuenta:  PAPER (dinero simulado){RESET}")
print(f"  {YELLOW}{'─'*40}{RESET}")

if app.account_value == 0:
    warn("Capital de cuenta = 0. La orden puede ser rechazada por fondos insuficientes.")

resp = input(f"\n  Escribe 'si' para enviar la orden o Enter para omitir: ").strip().lower()

if resp != 'si':
    warn("Envío de orden omitido por el usuario")
    warn("Para completar este test, repítelo y confirma con 'si'")
    conn_manager.disconnect()
    print(f"\n{'─'*50}")
    print(f"  {YELLOW}Test 5 omitido por el usuario{RESET}\n")
    sys.exit(0)

from modules.execution import place_bracket_moc
print(f"\n  Enviando bracket MOC a IBKR...")
result = place_bracket_moc(ticker, shares, tp_price, sl_price)

if result:
    ok(f"Bracket enviado correctamente")
    ok(f"Parent orderId: {result['parent_id']}")
    ok(f"TP orderId:     {result['tp_id']}")
    ok(f"SL orderId:     {result['sl_id']}")

    # Guardar para test_6
    db.set_state("test_parent_id", str(result['parent_id']))
    db.set_state("test_tp_id",     str(result['tp_id']))
    db.set_state("test_sl_id",     str(result['sl_id']))
    db.set_state("test_ticker",    ticker)
    db.set_state("test_shares",    str(shares))
    ok("Orden guardada en BD para test_6_bracket.py")

else:
    fail("Error enviando bracket a IBKR")
    fail("Revisa el log de IB Gateway para ver el error")

# ── 5.4 Verificar órdenes en BD ───────────────────────────────────────────────
print(f"\n  [5.4] Verificando registro en base de datos...")
from datetime import date
orders = db.get_open_orders(date.today().isoformat())
if orders:
    ok(f"{len(orders)} orden(es) registradas en BD")
    for o in orders:
        print(f"    → {o['ticker']} {o['order_type']} status={o['status']} ibkr_id={o['ibkr_order_id']}")
else:
    warn("Sin órdenes registradas en BD (puede tardar un momento)")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Órdenes OK — continúa con test_6_bracket.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores en órdenes — revisar modules/execution.py{RESET}\n")
    sys.exit(1)
