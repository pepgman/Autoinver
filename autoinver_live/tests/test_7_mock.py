#!/usr/bin/env python3
"""
AutoInver Live — test_7_mock.py
Simula el flujo completo de un día con mock. NO necesita IB Gateway.
Replica test_7_flujo.py con MockIBKRApp.
Uso: python tests\test_7_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import random
import time
import threading
from datetime import date, timedelta
from unittest.mock import patch

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")
def step(msg): print(f"\n  {BOLD}[{msg}]{RESET}")

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 7/7 MOCK — FLUJO COMPLETO (sin Gateway){RESET}")
print(f"{BOLD}{'─'*50}{RESET}\n")

import db
db.init_db()

from config import UNIVERSE, TAKE_PROFIT_PCT, STOP_LOSS_PCT

# ─── MOCK ─────────────────────────────────────────────────────────────────────

def make_price_series(start, days, trend=0.0, volatility=0.015, seed=42):
    random.seed(seed)
    prices = [start]
    for _ in range(days - 1):
        prices.append(round(prices[-1] * (1 + trend + random.gauss(0, volatility)), 4))
    return prices

class MockApp:
    connected      = True
    account_value  = 50_000.0
    next_order_id  = 3000
    order_statuses = {}
    positions      = {}
    _orders        = []
    _lock          = threading.Lock()

    def __init__(self):
        # Precios para universo y SPY
        self._universe = {}
        for i, t in enumerate(UNIVERSE):
            if i == 0:
                # Primera acción con bajada fuerte → RSI bajo
                prices = make_price_series(150.0, 380, trend=0.0001, volatility=0.010, seed=i)
                for _ in range(15):
                    prices.append(round(prices[-1] * 0.980, 4))
            else:
                prices = make_price_series(100.0 + i*20, 395, trend=0.0005, volatility=0.012, seed=i+10)
            self._universe[t] = prices
        self._spy = make_price_series(480.0, 640, trend=0.0002, volatility=0.005, seed=99)

    def get_next_order_id(self):
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def get_historical_data(self, ticker, duration="400 D", bar_size="1 day"):
        days = int(duration.split()[0])
        prices = self._spy[-days:] if ticker == "SPY" else self._universe.get(ticker, [])[-days:]
        if not prices:
            return None
        base = date.today() - timedelta(days=len(prices))
        return [{"date": (base + timedelta(days=i)).strftime("%Y%m%d"),
                 "open": round(p*0.999,4), "high": round(p*1.005,4),
                 "low":  round(p*0.995,4), "close": p,
                 "volume": random.randint(2_000_000, 8_000_000)}
                for i, p in enumerate(prices)]

    def placeOrder(self, order_id, contract, order):
        self._orders.append({"order_id": order_id, "ticker": contract.symbol,
                              "action": order.action, "type": order.orderType,
                              "qty": order.totalQuantity})
        def confirm():
            time.sleep(0.05)
            self.order_statuses[order_id] = {
                "status": "Submitted", "filled": 0,
                "avgFillPrice": 0.0, "remaining": order.totalQuantity,
            }
        threading.Thread(target=confirm, daemon=True).start()

    def cancelOrder(self, order_id, t=""):
        if order_id in self.order_statuses:
            self.order_statuses[order_id]["status"] = "Cancelled"

    def simulate_fill(self, order_id, price):
        qty = self.order_statuses.get(order_id, {}).get("remaining", 1)
        self.order_statuses[order_id] = {
            "status": "Filled", "filled": qty,
            "avgFillPrice": price, "remaining": 0,
        }

mock_app = MockApp()

# Limpiar BD
with db.get_db() as conn:
    conn.execute("DELETE FROM trades")
    conn.execute("DELETE FROM system_state")
ok("BD limpiada para el test")

# ── PASO 1: Señal ─────────────────────────────────────────────────────────────
step("PASO 1/6 — Calcular señal (15:50 ET)")

with patch("modules.signal.conn_manager") as ms, \
     patch("modules.filters.conn_manager") as mf, \
     patch("modules.execution.conn_manager") as me, \
     patch("scheduler.conn_manager") as msc:

    ms.app = mf.app = me.app = msc.app = mock_app
    msc.is_connected = True

    import scheduler as sched_module
    sched_module.conn_manager.app = mock_app

    from scheduler import (job_calculate_signal, job_place_order,
                           job_check_fill, job_morning_check, job_eod_close)

    job_calculate_signal()
    signal = db.get_signal(date.today().isoformat())
    if signal:
        ok(f"Señal: {signal['ticker']} RSI={signal['rsi_value']:.2f} Score en ranking")
        ok(f"Filtro: {'pasado' if signal['filter_passed'] else 'bloqueado'} — {signal['filter_reason']}")
    else:
        fail("Señal no guardada")
        sys.exit(1)

    # ── PASO 2: Orden ─────────────────────────────────────────────────────────
    step("PASO 2/6 — Enviar orden (15:55 ET)")

    db.save_signal({**signal, "filter_passed": 1, "filter_reason": "mock OK"})
    job_place_order()

    parent_id_str = db.get_state("today_parent_id")
    if parent_id_str:
        ok(f"Orden enviada: parent_id={parent_id_str}")
    else:
        fail("Orden no enviada")
        sys.exit(1)

    # ── PASO 3: Fill ──────────────────────────────────────────────────────────
    step("PASO 3/6 — Verificar fill (16:05 ET)")

    fill_price = signal["entry_price"] * 1.001
    with patch("scheduler.check_parent_fill", return_value=fill_price):
        job_check_fill()

    trade = db.get_open_trade()
    if trade:
        ok(f"Trade abierto: {trade['ticker']} x{trade['shares']} @${trade['entry_price']:.4f}")
        real_tp = float(db.get_state("today_real_tp", "0"))
        real_sl = float(db.get_state("today_real_sl", "0"))
        ok(f"TP real=${real_tp:.4f} SL real=${real_sl:.4f}")
    else:
        fail("Trade no registrado")
        sys.exit(1)

    # ── PASO 4: Morning check ─────────────────────────────────────────────────
    step("PASO 4/6 — Morning check (09:35 ET D+1)")

    mock_app.positions[trade["ticker"]] = {
        "position": trade["shares"], "marketPrice": fill_price * 1.003,
        "avgCost": fill_price, "unrealizedPNL": fill_price * trade["shares"] * 0.003,
    }
    job_morning_check()
    ok("Morning check sin errores")

    # ── PASO 5: Escenarios de salida ──────────────────────────────────────────
    step("PASO 5/6 — Escenarios de salida")

    # Escenario A: TP
    print("  Escenario A — TP...")
    tp_id = int(db.get_state("today_tp_id", "0"))
    sl_id = int(db.get_state("today_sl_id", "0"))

    mock_app.order_statuses[tp_id] = {"status": "Filled", "filled": trade["shares"], "avgFillPrice": real_tp}
    mock_app.order_statuses[sl_id] = {"status": "Cancelled", "filled": 0, "avgFillPrice": 0}
    mock_app.positions.pop(trade["ticker"], None)

    job_eod_close()
    if db.get_open_trade() is None:
        pnl_tp = (real_tp - fill_price) * trade["shares"]
        ok(f"TP: exit=${real_tp:.4f} P&L=${pnl_tp:.2f}")
    else:
        fail("Trade debería estar cerrado por TP")

    # Escenario B: SL
    print("  Escenario B — SL...")
    from modules.execution import calc_shares
    shares2   = calc_shares(mock_app.account_value, signal["entry_price"])
    real_sl_b = round(fill_price * (1 - STOP_LOSS_PCT / 100), 4)
    trade_id2 = db.open_trade({
        "date_entry": date.today().isoformat(), "ticker": signal["ticker"],
        "shares": shares2, "entry_price": fill_price,
        "ibkr_parent_id": 9001, "notes": "mock SL",
    })
    db.set_state("today_trade_id", str(trade_id2))
    db.set_state("today_tp_id", "9002")
    db.set_state("today_sl_id", "9003")

    mock_app.order_statuses[9002] = {"status": "Cancelled", "filled": 0, "avgFillPrice": 0}
    mock_app.order_statuses[9003] = {"status": "Filled", "filled": shares2, "avgFillPrice": real_sl_b}
    mock_app.positions.pop(signal["ticker"], None)

    job_eod_close()
    if db.get_open_trade() is None:
        pnl_sl = (real_sl_b - fill_price) * shares2
        ok(f"SL: exit=${real_sl_b:.4f} P&L=${pnl_sl:.2f}")
    else:
        fail("Trade debería estar cerrado por SL")

    # Escenario C: EOD
    print("  Escenario C — EOD forzado...")
    shares3   = calc_shares(mock_app.account_value, signal["entry_price"])
    eod_price = fill_price * 1.002
    trade_id3 = db.open_trade({
        "date_entry": date.today().isoformat(), "ticker": signal["ticker"],
        "shares": shares3, "entry_price": fill_price,
        "ibkr_parent_id": 9010, "notes": "mock EOD",
    })
    db.set_state("today_trade_id", str(trade_id3))
    db.set_state("today_tp_id", "0")
    db.set_state("today_sl_id", "0")
    mock_app.positions[signal["ticker"]] = {
        "position": shares3, "marketPrice": eod_price,
        "avgCost": fill_price, "unrealizedPNL": (eod_price - fill_price) * shares3,
    }

    with patch("scheduler.close_position_market", return_value=True):
        job_eod_close()

    if db.get_open_trade() is None:
        pnl_eod = (eod_price - fill_price) * shares3
        ok(f"EOD: exit=${eod_price:.4f} P&L=${pnl_eod:.2f}")
    else:
        fail("Trade debería estar cerrado por EOD")

# ── PASO 6: Estadísticas ──────────────────────────────────────────────────────
step("PASO 6/6 — Estadísticas y risk")

stats = db.get_stats()
ok(f"Trades: {stats['total_trades']} | Wins: {stats['wins']} | Losses: {stats['losses']}")
ok(f"P&L total: ${stats['total_pnl']:.2f} | Win rate: {stats['win_rate']}%")

from modules.risk import get_risk_status
risk = get_risk_status()
if not risk["halted"]:
    ok(f"Risk OK: diario={risk['daily_pnl_pct']}% semanal={risk['weekly_pnl_pct']}%")
else:
    warn(f"Risk halted: {risk['halt_reason']}")

eventos = db.get_recent_events(10)
ok(f"{len(eventos)} eventos en log")

# ─── RESULTADO FINAL ──────────────────────────────────────────────────────────
print(f"\n{BOLD}{'═'*50}{RESET}")
print(f"{BOLD}  RESULTADO FINAL — TEST 7/7 MOCK{RESET}")
print(f"{'═'*50}")
print(f"  {GREEN}✓ Pasados:  {passed}{RESET}")
print(f"  {RED}✗ Fallados: {failed}{RESET}")
print(f"{'═'*50}")

if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ Flujo completo mock OK{RESET}")
    print(f"  {GREEN}{BOLD}✓ Sistema listo para tests con Gateway el lunes{RESET}\n")
    print(f"  Orden de ejecución el lunes:")
    print(f"    1. python reset_db.py")
    print(f"    2. python tests\\test_2_conexion.py")
    print(f"    3. python tests\\test_3_datos.py")
    print(f"    4. python tests\\test_4_filtros.py")
    print(f"    5. python tests\\test_5_ordenes.py")
    print(f"    6. python tests\\test_6_bracket.py")
    print(f"    7. python tests\\test_7_flujo.py")
    print(f"    8. python main.py\n")
else:
    print(f"\n  {RED}{BOLD}✗ Hay errores — revisar antes de conectar a IBKR{RESET}\n")
    sys.exit(1)
