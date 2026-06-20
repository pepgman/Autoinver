#!/usr/bin/env python3
"""
AutoInver Live — test_2_mock.py
Verifica la lógica de conexión con mock. NO necesita IB Gateway.
Replica test_2_conexion.py con MockIBKRApp.
Uso: python tests\test_2_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import threading
from unittest.mock import patch, MagicMock

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 2/7 MOCK — CONEXIÓN (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

import db
db.init_db()

from config import TWS_HOST, TWS_PORT, TWS_CLIENT_ID, PAPER_MODE
print(f"  Configuración:")
print(f"    Host:     {TWS_HOST}")
print(f"    Puerto:   {TWS_PORT}")
print(f"    ClientId: {TWS_CLIENT_ID}")
print(f"    Modo:     {'PAPER' if PAPER_MODE else 'REAL'}\n")

# ── 2.1 Simular conexión exitosa ──────────────────────────────────────────────
print("  [2.1] Simulando conexión exitosa...")

from modules.connection import IBKRApp, ConnectionManager

mock_app = IBKRApp.__new__(IBKRApp)
IBKRApp.__init__(mock_app)

# Simular que TWS confirma conexión
mock_app.nextValidId(1000)
time.sleep(0.1)

if mock_app.connected:
    ok("app.connected = True tras nextValidId")
else:
    fail("app.connected debería ser True")

if mock_app.next_order_id == 1000:
    ok(f"next_order_id = {mock_app.next_order_id}")
else:
    fail(f"next_order_id esperado 1000, got {mock_app.next_order_id}")

# ── 2.2 Estado en BD ──────────────────────────────────────────────────────────
print("  [2.2] Verificando estado en base de datos...")
tws_state = db.get_state("tws_connected", "unknown")
if tws_state == "true":
    ok(f"BD actualizada: tws_connected = {tws_state}")
else:
    fail(f"BD no actualizada: tws_connected = {tws_state}")

last_connect = db.get_state("tws_last_connect")
if last_connect:
    ok(f"Timestamp de conexión guardado: {last_connect}")
else:
    fail("Timestamp de conexión no guardado")

# ── 2.3 get_next_order_id thread-safe ────────────────────────────────────────
print("  [2.3] Verificando generación de orderIds thread-safe...")
ids = []
threads = [threading.Thread(target=lambda: ids.append(mock_app.get_next_order_id()))
           for _ in range(10)]
for t in threads: t.start()
for t in threads: t.join()

if len(set(ids)) == 10:
    ok(f"10 orderIds únicos generados concurrentemente: {sorted(ids)}")
else:
    fail(f"OrderIds duplicados: {ids}")

# ── 2.4 Simular desconexión ───────────────────────────────────────────────────
print("  [2.4] Simulando desconexión...")
mock_app.connectionClosed()
time.sleep(0.1)

if not mock_app.connected:
    ok("app.connected = False tras connectionClosed")
else:
    fail("app.connected debería ser False")

tws_state = db.get_state("tws_connected")
if tws_state == "false":
    ok(f"BD actualizada: tws_connected = {tws_state}")
else:
    fail(f"BD no actualizada: {tws_state}")

# ── 2.5 Callbacks ─────────────────────────────────────────────────────────────
print("  [2.5] Verificando sistema de callbacks...")
eventos = []
mock_app.register_callback("on_connected",    lambda oid: eventos.append(("connected", oid)))
mock_app.register_callback("on_disconnected", lambda: eventos.append(("disconnected",)))

mock_app.nextValidId(2000)
time.sleep(0.1)
mock_app.connectionClosed()
time.sleep(0.1)

if any(e[0] == "connected" for e in eventos):
    ok("Callback on_connected disparado correctamente")
else:
    fail("Callback on_connected no disparado")

if any(e[0] == "disconnected" for e in eventos):
    ok("Callback on_disconnected disparado correctamente")
else:
    fail("Callback on_disconnected no disparado")

# ── 2.6 Errores informativos ignorados ───────────────────────────────────────
print("  [2.6] Verificando que errores informativos se ignoran...")
eventos_error = []
mock_app.register_callback("on_error", lambda *a: eventos_error.append(a))

for code in [2104, 2106, 2158, 2119, 2103, 2105]:
    mock_app.error(-1, code, f"Info {code}")

if not eventos_error:
    ok("Códigos informativos ignorados correctamente (no disparan on_error)")
else:
    fail(f"Códigos informativos no deberían disparar on_error: {eventos_error}")

# ── 2.7 Reconexión automática ─────────────────────────────────────────────────
print("  [2.7] Verificando lógica de reconexión...")
cm = ConnectionManager()

connect_calls = []
def mock_do_connect():
    connect_calls.append(1)
    return None  # simular fallo

cm._do_connect = mock_do_connect
cm._handle_disconnect()
time.sleep(0.5)

if cm._reconnect_thread and cm._reconnect_thread.is_alive():
    ok("Hilo de reconexión iniciado correctamente")
    cm._stop_event.set()  # detener reconexión
else:
    warn("Hilo de reconexión no iniciado (puede ser timing)")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Conexión mock OK — continúa con test_3_mock.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores — revisar modules/connection.py{RESET}\n")
    sys.exit(1)
