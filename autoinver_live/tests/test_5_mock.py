#!/usr/bin/env python3
"""
AutoInver Live — test_5_mock.py
Verifica el envío de órdenes con mock. NO necesita IB Gateway.
Replica test_5_ordenes.py con MockIBKRApp.
Uso: python tests\test_5_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import math
import threading
from datetime import date
from unittest.mock import patch

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 5/7 MOCK — ÓRDENES (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

import db
db.init_db()

from config import UNIVERSE, TAKE_PROFIT_PCT, STOP_LOSS_PCT, FIXED_CAPITAL

# ─── MOCK ─────────────────────────────────────────────────────────────────────

class MockApp:
    connected     = True
    account_value = 50_000.0
    next_order_id = 1000
    _lock         = threading.Lock()
    order_statuses = {}
    positions      = {}
    _orders        = []

    def get_next_order_id(self):
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def placeOrder(self, order_id, contract, order):
        self._orders.append({
            "order_id": order_id,
            "ticker":   contract.symbol,
            "action":   order.action,
            "type":     order.orderType,
            "qty":      order.totalQuantity,
            "transmit": order.transmit,
        })
        def confirm():
            time.sleep(0.05)
            self.order_statuses[order_id] = {
                "status": "Submitted", "filled": 0,
                "avgFillPrice": 0.0, "remaining": order.totalQuantity,
            }
        threading.Thread(target=confirm, daemon=True).start()

    def cancelOrder(self, order_id, manual_cancel_time=""):
        if order_id in self.order_statuses:
            self.order_statuses[order_id]["status"] = "Cancelled"

mock_app = MockApp()

ticker   = UNIVERSE[0]
price    = 142.50
tp_price = round(price * (1 + TAKE_PROFIT_PCT / 100), 4)
sl_price = round(price * (1 - STOP_LOSS_PCT / 100), 4)

# ── 5.1 Construcción de órdenes ───────────────────────────────────────────────
print("  [5.1] Verificando construcción de órdenes...")
from modules.execution import make_moc_order, make_limit_order, make_stop_order

shares = 70
oca    = f"AUTOINVER_TEST_{ticker}"

moc = make_moc_order("BUY", shares)
if moc.orderType == "MOC" and moc.action == "BUY" and moc.totalQuantity == shares:
    ok(f"MOC order: BUY {shares} MOC transmit={moc.transmit}")
else:
    fail(f"MOC order incorrecta: {moc.orderType} {moc.action} {moc.totalQuantity}")

lmt = make_limit_order("SELL", shares, tp_price, 1000, oca)
if lmt.orderType == "LMT" and lmt.lmtPrice == tp_price and lmt.ocaGroup == oca:
    ok(f"LMT order: SELL {shares} @${lmt.lmtPrice} OCA={lmt.ocaGroup}")
else:
    fail(f"LMT order incorrecta")

stp = make_stop_order("SELL", shares, sl_price, 1000, oca, transmit=True)
if stp.orderType == "STP" and stp.auxPrice == sl_price and stp.transmit == True:
    ok(f"STP order: SELL {shares} @${stp.auxPrice} transmit=True")
else:
    fail(f"STP order incorrecta")

# ── 5.2 calc_shares ───────────────────────────────────────────────────────────
print("  [5.2] Verificando cálculo de shares...")
from modules.execution import calc_shares

shares_calc = calc_shares(mock_app.account_value, price)
expected    = math.floor(FIXED_CAPITAL / price)

if shares_calc == expected:
    ok(f"Shares: floor({FIXED_CAPITAL}/{price}) = {shares_calc}")
else:
    fail(f"Shares: esperado {expected}, got {shares_calc}")

# Precio muy alto → 0 shares
shares_zero = calc_shares(mock_app.account_value, 99999.0)
if shares_zero == 0:
    ok("Precio muy alto → 0 shares (correcto)")
else:
    fail(f"Precio muy alto debería dar 0 shares, got {shares_zero}")

# Precio = 0 → 0 shares
shares_cero = calc_shares(mock_app.account_value, 0)
if shares_cero == 0:
    ok("Precio = 0 → 0 shares (correcto)")
else:
    fail(f"Precio 0 debería dar 0 shares, got {shares_cero}")

# ── 5.3 Contrato con exchange mapping ────────────────────────────────────────
print("  [5.3] Verificando contratos IBKR...")
from modules.connection import make_stock_contract

for t, expected_exch in [("AMD", None), ("COIN", "NASDAQ"), ("SNAP", "NYSE"), ("XYZ", None)]:
    contract = make_stock_contract(t)
    if contract.symbol == t and contract.secType == "STK" and contract.exchange == "SMART":
        exch = getattr(contract, "primaryExch", None)
        if expected_exch:
            if exch == expected_exch:
                ok(f"{t}: SMART routing + primaryExch={exch}")
            else:
                fail(f"{t}: primaryExch esperado {expected_exch}, got {exch}")
        else:
            ok(f"{t}: SMART routing sin primaryExch específico")
    else:
        fail(f"{t}: contrato incorrecto")

# ── 5.4 place_bracket_moc ────────────────────────────────────────────────────
print("  [5.4] Enviando bracket MOC mock...")
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app
    from modules.execution import place_bracket_moc
    result = place_bracket_moc(ticker, shares_calc, tp_price, sl_price)

if result:
    ok(f"Bracket enviado: parent={result['parent_id']} tp={result['tp_id']} sl={result['sl_id']}")
else:
    fail("place_bracket_moc retornó None")
    sys.exit(1)

time.sleep(0.3)

# ── 5.5 Verificar estructura del bracket ─────────────────────────────────────
print("  [5.5] Verificando estructura del bracket...")
orders = mock_app._orders
tipos   = [o["type"]   for o in orders]
actions = [o["action"] for o in orders]

if "MOC" in tipos:
    ok("Orden MOC presente")
else:
    fail("Falta orden MOC")

if "LMT" in tipos:
    ok("Orden LMT (TP) presente")
else:
    fail("Falta orden LMT")

if "STP" in tipos:
    ok("Orden STP (SL) presente")
else:
    fail("Falta orden STP")

if actions.count("BUY") == 1 and actions.count("SELL") == 2:
    ok("Acciones correctas: 1 BUY + 2 SELL")
else:
    fail(f"Acciones incorrectas: {actions}")

# Verificar que solo la última orden tiene transmit=True
transmits = [o["transmit"] for o in orders]
if transmits[-1] == True and all(t == False for t in transmits[:-1]):
    ok("transmit=False en parent y TP, transmit=True solo en SL (correcto)")
else:
    fail(f"transmit incorrecto: {transmits}")

# ── 5.6 Verificar BD ──────────────────────────────────────────────────────────
print("  [5.6] Verificando registro en BD...")
orders_bd = db.get_open_orders(date.today().isoformat())
if orders_bd:
    ok(f"{len(orders_bd)} orden(es) registradas en BD")
    o = orders_bd[0]
    ok(f"Orden: {o['ticker']} {o['order_type']} status={o['status']}")
else:
    fail("Sin órdenes en BD")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Órdenes mock OK — continúa con test_6_mock.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores — revisar modules/execution.py{RESET}\n")
    sys.exit(1)
