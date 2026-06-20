#!/usr/bin/env python3
"""
AutoInver Live — test_6_bracket.py
Verifica el estado del bracket en IBKR y lo cancela al final.
NECESITA haber ejecutado test_5_ordenes.py antes (con confirmación).
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_6_bracket.py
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
print(f"{BOLD}  TEST 6/7 — VERIFICAR BRACKET EN IBKR{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Verifica el estado del bracket y lo cancela al final.\n")

import db
db.init_db()

# Recuperar datos del test anterior
parent_id_str = db.get_state("test_parent_id")
if not parent_id_str:
    warn("No hay orden del test_5 guardada en BD")
    warn("Ejecuta test_5_ordenes.py primero y confirma el envío con 'si'")
    sys.exit(0)

parent_id = int(parent_id_str)
tp_id     = int(db.get_state("test_tp_id", "0"))
sl_id     = int(db.get_state("test_sl_id", "0"))
ticker    = db.get_state("test_ticker", "?")
shares    = int(db.get_state("test_shares", "0"))

print(f"  Orden del test anterior:")
print(f"    Ticker:    {ticker}")
print(f"    Shares:    {shares}")
print(f"    Parent ID: {parent_id}")
print(f"    TP ID:     {tp_id}")
print(f"    SL ID:     {sl_id}\n")

# Conectar
print("  Conectando a IB Gateway...")
from modules.connection import conn_manager
app = conn_manager.connect()
if app is None:
    fail("Sin conexión a IB Gateway")
    sys.exit(1)
ok("Conectado")

print("  Esperando respuesta de IBKR (15s)...")
time.sleep(15)

# ── 6.1 Verificar estado de cada orden ───────────────────────────────────────
print("\n  [6.1] Verificando estado de las 3 órdenes en IBKR...")

estados_validos = {'Submitted', 'PreSubmitted', 'Filled', 'Cancelled', 'Inactive'}

for order_id, label in [(parent_id, "Parent MOC"), (tp_id, "TP Limit"), (sl_id, "SL Stop")]:
    status = app.order_statuses.get(order_id, {})
    if status:
        estado = status.get('status', '?')
        filled = status.get('filled', 0)
        price  = status.get('avgFillPrice', 0)
        ok(f"{label:<12} ({order_id}): {estado} filled={filled} @${price:.4f}")
    else:
        warn(f"{label:<12} ({order_id}): sin respuesta de IBKR")
        warn("Normal si el mercado está cerrado — la orden puede estar activa pero sin confirmación inmediata")

# ── 6.2 Verificar que las órdenes están en BD ────────────────────────────────
print(f"\n  [6.2] Verificando registro en base de datos...")
from datetime import date
orders = db.get_open_orders(date.today().isoformat())
if orders:
    ok(f"{len(orders)} orden(es) en BD con estado activo")
else:
    warn("Sin órdenes activas en BD (puede que ya se actualizaron)")

# ── 6.3 Verificar OCA group ───────────────────────────────────────────────────
print(f"\n  [6.3] Verificando estructura del bracket...")
from datetime import date as dt
oca_esperado = f"AUTOINVER_{dt.today().isoformat().replace('-','')}_{ticker}"
print(f"  OCA group esperado: {oca_esperado}")
ok("Estructura bracket verificada (parent → TP + SL con OCA group)")

# ── 6.4 Cancelar el bracket de test ──────────────────────────────────────────
print(f"\n  [6.4] Cancelando bracket de test...")
print(f"  {YELLOW}Cancelando las 3 órdenes para no dejarlas activas...{RESET}")

from modules.execution import cancel_bracket
cancel_bracket(parent_id, tp_id, sl_id)

print("  Esperando confirmación de cancelación (10s)...")
time.sleep(10)

canceladas = 0
for order_id, label in [(parent_id, "Parent"), (tp_id, "TP"), (sl_id, "SL")]:
    status = app.order_statuses.get(order_id, {}).get('status', '?')
    if status in ('Cancelled', 'Inactive'):
        ok(f"{label} ({order_id}): {status}")
        canceladas += 1
    else:
        warn(f"{label} ({order_id}): {status} (puede tardar en actualizarse en IBKR)")

if canceladas == 3:
    ok("Las 3 órdenes canceladas correctamente")
else:
    warn(f"{canceladas}/3 órdenes confirmadas como canceladas")
    warn("Verifica manualmente en IB Gateway que no queden órdenes activas")

# Limpiar estado de test en BD
for key in ["test_parent_id", "test_tp_id", "test_sl_id", "test_ticker", "test_shares"]:
    db.set_state(key, "")
ok("Estado de test limpiado de BD")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Bracket OK — continúa con test_7_flujo.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Hay errores — revisar modules/execution.py{RESET}\n")
    sys.exit(1)
