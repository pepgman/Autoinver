#!/usr/bin/env python3
"""
AutoInver Live — test_2_conexion.py
Verifica la conexión a IB Gateway y recepción de datos de cuenta.
NECESITA IB Gateway abierto en modo paper.
Uso: python tests/test_2_conexion.py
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
print(f"{BOLD}  TEST 2/7 — CONEXIÓN A IB GATEWAY{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Necesita IB Gateway abierto en modo paper.\n")

from config import TWS_HOST, TWS_PORT, TWS_CLIENT_ID, PAPER_MODE
print(f"  Configuración:")
print(f"    Host:     {TWS_HOST}")
print(f"    Puerto:   {TWS_PORT}")
print(f"    ClientId: {TWS_CLIENT_ID}")
print(f"    Modo:     {'PAPER' if PAPER_MODE else 'REAL'}\n")

# ── 2.1 Conexión inicial ──────────────────────────────────────────────────────
print("  [2.1] Intentando conectar a IB Gateway...")
from modules.connection import conn_manager

app = conn_manager.connect()

if app is None:
    fail("No se pudo conectar a IB Gateway")
    print(f"\n  {YELLOW}Verifica:{RESET}")
    print(f"    - IB Gateway está abierto")
    print(f"    - Modo paper seleccionado")
    print(f"    - Puerto {TWS_PORT} habilitado en Configure → Settings → API")
    print(f"    - 'Enable ActiveX and Socket Clients' activado")
    sys.exit(1)

ok(f"Conectado a IB Gateway puerto {TWS_PORT}")

# ── 2.2 nextValidId recibido ──────────────────────────────────────────────────
print("  [2.2] Verificando nextValidId...")
if app.next_order_id and app.next_order_id > 0:
    ok(f"nextValidId recibido: {app.next_order_id}")
else:
    fail("No se recibió nextValidId — la conexión no está completa")

# ── 2.3 Estado de conexión ────────────────────────────────────────────────────
print("  [2.3] Verificando estado de conexión...")
if app.connected:
    ok("app.connected = True")
else:
    fail("app.connected = False tras conectar")

# ── 2.4 Datos de cuenta ───────────────────────────────────────────────────────
print("  [2.4] Esperando datos de cuenta (20s)...")
time.sleep(20)

if app.account_value > 0:
    ok(f"Capital de cuenta: ${app.account_value:,.2f}")
else:
    warn("Capital = 0. Puede tardar unos segundos más en llegar.")
    warn("Si persiste, verifica que la cuenta paper tiene fondos en IBKR.")

# ── 2.5 Test de reconexión ────────────────────────────────────────────────────
print("  [2.5] Verificando estado en base de datos...")
import db
db.init_db()
tws_state = db.get_state("tws_connected", "unknown")
if tws_state == "true":
    ok(f"Estado TWS en BD: {tws_state}")
else:
    warn(f"Estado TWS en BD: {tws_state} (esperado 'true')")

# ── 2.6 get_next_order_id thread-safe ────────────────────────────────────────
print("  [2.6] Verificando generación de orderIds...")
id1 = app.get_next_order_id()
id2 = app.get_next_order_id()
id3 = app.get_next_order_id()
if id1 < id2 < id3:
    ok(f"OrderIds incrementales: {id1}, {id2}, {id3}")
else:
    fail(f"OrderIds no incrementales: {id1}, {id2}, {id3}")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

conn_manager.disconnect()

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Conexión OK — continúa con test_3_datos.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Problemas de conexión — revisar configuración de IB Gateway{RESET}\n")
    sys.exit(1)
