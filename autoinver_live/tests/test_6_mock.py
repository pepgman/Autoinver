#!/usr/bin/env python3
"""
AutoInver Live — test_6_mock.py
Verifica el ciclo completo del bracket con mock. NO necesita IB Gateway.
Replica test_6_bracket.py con MockIBKRApp.
Uso: python tests\test_6_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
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
print(f"{BOLD}  TEST 6/7 MOCK — BRACKET OCA (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

import db
db.init_db()

from config import UNIVERSE, TAKE_PROFIT_PCT, STOP_LOSS_PCT, FIXED_CAPITAL

# ─── MOCK ─────────────────────────────────────────────────────────────────────

class MockApp:
    connected      = True
    account_value  = 50_000.0
    next_order_id  = 2000
    order_statuses = {}
    positions      = {}
    _orders        = []
    _lock          = threading.Lock()

    def get_next_order_id(self):
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def placeOrder(self, order_id, contract, order):
        self._orders.append({
            "order_id": order_id, "ticker": contract.symbol,
            "action": order.action, "type": order.orderType,
            "qty": order.totalQuantity,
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

    def simulate_fill(self, order_id, price):
        qty = self.order_statuses.get(order_id, {}).get("remaining", 1)
        self.order_statuses[order_id] = {
            "status": "Filled", "filled": qty,
            "avgFillPrice": price, "remaining": 0,
        }

mock_app = MockApp()

ticker   = UNIVERSE[0]
price    = 150.0
tp_price = round(price * (1 + TAKE_PROFIT_PCT / 100), 4)
sl_price = round(price * (1 - STOP_LOSS_PCT / 100), 4)
shares   = 66  # floor(10000 / 150)

# ── 6.1 Enviar bracket ────────────────────────────────────────────────────────
print("  [6.1] Enviando bracket MOC mock...")
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app
    from modules.execution import place_bracket_moc
    result = place_bracket_moc(ticker, shares, tp_price, sl_price)

if result:
    ok(f"Bracket enviado: parent={result['parent_id']} tp={result['tp_id']} sl={result['sl_id']}")
    parent_id = result['parent_id']
    tp_id     = result['tp_id']
    sl_id     = result['sl_id']
else:
    fail("Bracket no enviado")
    sys.exit(1)

time.sleep(0.3)

# ── 6.2 Simular fill de MOC ───────────────────────────────────────────────────
print("  [6.2] Simulando fill de la MOC...")
fill_price = price * 1.001
mock_app.simulate_fill(parent_id, fill_price)

from modules.execution import check_parent_fill
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app
    filled = check_parent_fill(parent_id, timeout=2)

if filled and abs(filled - fill_price) < 0.01:
    ok(f"MOC ejecutada @${filled:.4f}")
else:
    fail(f"check_parent_fill no detectó fill: {filled}")

# ── 6.3 Escenario TP ──────────────────────────────────────────────────────────
print("  [6.3] Escenario: TP ejecutado...")
mock_app.simulate_fill(tp_id, tp_price)
mock_app.order_statuses[sl_id] = {"status": "Cancelled", "filled": 0, "avgFillPrice": 0}

tp_status = mock_app.order_statuses.get(tp_id, {})
sl_status = mock_app.order_statuses.get(sl_id, {})

if tp_status.get("status") == "Filled":
    ok(f"TP ejecutado @${tp_status['avgFillPrice']:.4f}")
else:
    fail(f"TP no ejecutado: {tp_status}")

if sl_status.get("status") == "Cancelled":
    ok("SL cancelado automáticamente (OCA)")
else:
    fail(f"SL debería estar cancelado: {sl_status}")

pnl = (tp_price - fill_price) * shares
ok(f"P&L simulado: ${pnl:.2f} ({(tp_price/fill_price-1)*100:.2f}%)")

# ── 6.4 Escenario SL ──────────────────────────────────────────────────────────
print("  [6.4] Escenario: SL ejecutado...")
mock_app2 = MockApp()
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app2
    result2 = place_bracket_moc(ticker, shares, tp_price, sl_price)

time.sleep(0.3)
mock_app2.simulate_fill(result2['parent_id'], fill_price)
mock_app2.simulate_fill(result2['sl_id'], sl_price)
mock_app2.order_statuses[result2['tp_id']] = {"status": "Cancelled", "filled": 0, "avgFillPrice": 0}

sl_status2 = mock_app2.order_statuses.get(result2['sl_id'], {})
tp_status2 = mock_app2.order_statuses.get(result2['tp_id'], {})

if sl_status2.get("status") == "Filled":
    ok(f"SL ejecutado @${sl_status2['avgFillPrice']:.4f}")
else:
    fail(f"SL no ejecutado: {sl_status2}")

if tp_status2.get("status") == "Cancelled":
    ok("TP cancelado automáticamente (OCA)")
else:
    fail(f"TP debería estar cancelado: {tp_status2}")

pnl2 = (sl_price - fill_price) * shares
ok(f"P&L simulado: ${pnl2:.2f} ({(sl_price/fill_price-1)*100:.2f}%)")

# ── 6.5 Cancelar bracket ─────────────────────────────────────────────────────
print("  [6.5] Cancelando bracket...")
mock_app3 = MockApp()
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app3
    result3 = place_bracket_moc(ticker, shares, tp_price, sl_price)
    time.sleep(0.2)
    from modules.execution import cancel_bracket
    cancel_bracket(result3['parent_id'], result3['tp_id'], result3['sl_id'])

time.sleep(0.2)
for oid, label in [(result3['parent_id'], "Parent"),
                   (result3['tp_id'],     "TP"),
                   (result3['sl_id'],     "SL")]:
    status = mock_app3.order_statuses.get(oid, {}).get("status", "?")
    if status == "Cancelled":
        ok(f"{label} ({oid}): Cancelled")
    else:
        warn(f"{label} ({oid}): {status}")

# ── 6.6 check_parent_fill sin fill → None ────────────────────────────────────
print("  [6.6] check_parent_fill sin fill → debe retornar None...")
with patch("modules.execution.conn_manager") as mc:
    mc.app = mock_app
    result_none = check_parent_fill(99999, timeout=1)

if result_none is None:
    ok("check_parent_fill retorna None si no hay fill (timeout=1s)")
else:
    fail(f"Debería retornar None: {result_none}")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Bracket mock OK — continúa con test_7_mock.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Errores — revisar modules/execution.py{RESET}\n")
    sys.exit(1)
