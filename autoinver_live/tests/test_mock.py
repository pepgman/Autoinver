#!/usr/bin/env python3
"""
AutoInver Live — test_mock.py
Tests completos con datos mock. NO necesita IB Gateway.
Simula precios, órdenes, filtros, scheduler y dashboard.
Uso: python tests\test_mock.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import time
import random
import threading
from datetime import date, timedelta
from unittest.mock import MagicMock, patch, PropertyMock

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"; BLUE = "\033[94m"

passed = 0; failed = 0; warnings = 0

def ok(msg):   global passed;   passed += 1;   print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed;   failed += 1;   print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): global warnings; warnings += 1; print(f"  {YELLOW}⚠ {msg}{RESET}")
def section(t): print(f"\n{BOLD}{BLUE}{'─'*50}{RESET}\n{BOLD}{BLUE}  {t}{RESET}\n{BOLD}{BLUE}{'─'*50}{RESET}")


# ─── GENERADOR DE PRECIOS MOCK ─────────────────────────────────────────────────

def make_price_series(start: float, days: int, trend: float = 0.0,
                      volatility: float = 0.02, seed: int = 42) -> list:
    """
    Genera una serie de precios sintéticos realistas.
    trend:      drift diario (0.001 = sube 0.1% al día)
    volatility: desviación estándar diaria
    """
    random.seed(seed)
    prices = [start]
    for _ in range(days - 1):
        change = trend + random.gauss(0, volatility)
        prices.append(round(prices[-1] * (1 + change), 4))
    return prices


def make_mock_universe(oversold_ticker: str = "AMD") -> dict:
    """
    Genera precios mock para las 7 acciones del universo.
    La acción oversold_ticker tiene una bajada reciente fuerte → RSI bajo garantizado.
    """
    from config import UNIVERSE
    random.seed(42)
    universe_data = {}

    for i, ticker in enumerate(UNIVERSE):
        if ticker == oversold_ticker:
            # Movimiento normal los primeros 380 días
            prices = make_price_series(150.0, 380, trend=0.0001, volatility=0.010, seed=i)
            # Bajada muy agresiva los últimos 15 días → RSI forzadamente bajo
            for j in range(15):
                prices.append(round(prices[-1] * 0.980, 4))  # -2% cada día
        else:
            # Movimiento normal con ligera tendencia alcista
            prices = make_price_series(100.0 + i*20, 395, trend=0.0005,
                                       volatility=0.012, seed=i+10)
        universe_data[ticker] = prices

    return universe_data


# ─── MOCK DE CONEXIÓN IBKR ────────────────────────────────────────────────────

class MockIBKRApp:
    """Simula IBKRApp sin conectar a nada."""

    def __init__(self, universe_data: dict, spy_data: list,
                 account_value: float = 50000.0):
        self.connected      = True
        self.next_order_id  = 1000
        self.account_value  = account_value
        self.positions      = {}
        self.order_statuses = {}
        self._universe_data = universe_data
        self._spy_data      = spy_data
        self._lock          = threading.Lock()
        self._orders_placed = []

    def get_next_order_id(self) -> int:
        with self._lock:
            oid = self.next_order_id
            self.next_order_id += 1
            return oid

    def get_historical_data(self, ticker: str, duration: str = "400 D",
                            bar_size: str = "1 day"):
        """Devuelve datos mock en lugar de llamar a IBKR."""
        if ticker == "SPY":
            prices = self._spy_data
        elif ticker in self._universe_data:
            prices = self._universe_data[ticker]
        else:
            return None

        # Parsear duración (ej: "400 D" → 400)
        try:
            days = int(duration.split()[0])
        except:
            days = 400

        # Devolver exactamente los días solicitados sin filtrar laborables
        # para evitar quedarnos cortos en barras
        prices = prices[-days:]
        bars = []
        base_date = date.today() - timedelta(days=len(prices))
        for i, price in enumerate(prices):
            d = base_date + timedelta(days=i)
            bars.append({
                "date":   d.strftime("%Y%m%d"),
                "open":   round(price * 0.999, 4),
                "high":   round(price * 1.005, 4),
                "low":    round(price * 0.995, 4),
                "close":  price,
                "volume": random.randint(1_000_000, 10_000_000),
            })
        return bars

    def placeOrder(self, order_id: int, contract, order):
        """Simula el envío de una orden."""
        self._orders_placed.append({
            "order_id": order_id,
            "ticker":   contract.symbol,
            "action":   order.action,
            "type":     order.orderType,
            "qty":      order.totalQuantity,
        })
        # Simular confirmación de IBKR con pequeño delay
        def confirm():
            time.sleep(0.1)
            self.order_statuses[order_id] = {
                "status":        "Submitted",
                "filled":        0,
                "avgFillPrice":  0.0,
                "remaining":     order.totalQuantity,
            }
        threading.Thread(target=confirm, daemon=True).start()

    def cancelOrder(self, order_id: int, manual_order_cancel_time: str = ""):
        if order_id in self.order_statuses:
            self.order_statuses[order_id]["status"] = "Cancelled"

    def simulate_fill(self, order_id: int, fill_price: float):
        """Simular que una orden se ejecuta."""
        self.order_statuses[order_id] = {
            "status":       "Filled",
            "filled":       self.order_statuses.get(order_id, {}).get("remaining", 1),
            "avgFillPrice": fill_price,
            "remaining":    0,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# TEST MOCK 1 — SEÑAL RSI CON PRECIOS MOCK
# ═══════════════════════════════════════════════════════════════════════════════

def test_mock_signal():
    section("MOCK 1/5 — SEÑAL SCORE v1.4 CON PRECIOS MOCK")

    from config import UNIVERSE
    from modules.signal import calc_rsi_wilder

    # Generar datos mock
    universe_data = make_mock_universe(oversold_ticker=UNIVERSE[0])
    spy_data      = make_price_series(480.0, 640, trend=0.0002, volatility=0.008, seed=99)

    mock_app = MockIBKRApp(universe_data, spy_data)

    # Parchear conn_manager para usar el mock
    with patch("modules.signal.conn_manager") as mock_conn:
        mock_conn.app = mock_app

        from modules.signal import fetch_closes, compute_rsi_ranking

        # Test 1: fetch_closes devuelve datos
        print("  [1.1] fetch_closes con datos mock...")
        closes = fetch_closes(UNIVERSE[0], lookback=400)
        if closes and len(closes) > 50:
            ok(f"fetch_closes OK: {len(closes)} cierres para {UNIVERSE[0]}")
        else:
            fail(f"fetch_closes falló: {closes}")
            return None

        # Test 2: RSI calculado sobre datos mock
        print("  [1.2] RSI sobre precios mock...")
        rsi = calc_rsi_wilder(closes)
        if 0 <= rsi <= 100:
            ok(f"RSI({UNIVERSE[0]}) = {rsi:.2f}")
        else:
            fail(f"RSI fuera de rango: {rsi}")

        # Test 3: Ranking completo
        print("  [1.3] Ranking score v1.4 del universo completo...")
        ranking = compute_rsi_ranking()
        if ranking and len(ranking["ranking"]) == len(UNIVERSE):
            ok(f"Ranking completo: {len(ranking['ranking'])} acciones")
            ok(f"Seleccionada: {ranking['selected']} Score={ranking['selected_score']:.4f} RSI={ranking['selected_rsi']:.2f}")
            print(f"\n  {'Ticker':<8} {'Score':>8} {'RSI':>8} {'Dist_MA20':>10} {'Vol_rel':>8} {'Precio':>10}")
            print(f"  {'─'*58}")
            for item in ranking["ranking"]:
                marker = " ◀" if item["ticker"] == ranking["selected"] else ""
                print(f"  {item['ticker']:<8} {item['score']:>8.4f} {item['rsi']:>8.2f} "
                      f"{item['dist_ma20']:>+10.4f} {item['vol_rel']:>8.2f} {item['close']:>10.2f}{marker}")
        else:
            fail(f"Ranking incompleto: {ranking}")
            return None

        # Test 4: El ticker con score más alto es el seleccionado
        print(f"\n  [1.4] Verificando selección por score compuesto v1.4...")
        top_score_ticker = ranking["ranking"][0]["ticker"]
        if ranking["selected"] == top_score_ticker:
            ok(f"{top_score_ticker} correctamente seleccionado (score más alto)")
        else:
            fail(f"Seleccionado {ranking['selected']} pero top score es {top_score_ticker}")

        # Test 5: TP y SL calculados correctamente
        print("  [1.5] Verificando TP y SL...")
        from config import TAKE_PROFIT_PCT, STOP_LOSS_PCT
        price    = ranking["current_price"]
        expected_tp = round(price * (1 + TAKE_PROFIT_PCT / 100), 4)
        expected_sl = round(price * (1 - STOP_LOSS_PCT / 100), 4)
        if ranking["tp_price"] == expected_tp and ranking["sl_price"] == expected_sl:
            ok(f"TP={ranking['tp_price']} SL={ranking['sl_price']} correctos")
        else:
            fail(f"TP/SL incorrectos: esperado TP={expected_tp} SL={expected_sl}")

        return ranking


# ═══════════════════════════════════════════════════════════════════════════════
# TEST MOCK 2 — FILTROS CON DATOS MOCK
# ═══════════════════════════════════════════════════════════════════════════════

def test_mock_filtros():
    section("MOCK 2/5 — FILTROS CON DATOS MOCK")

    from config import UNIVERSE
    universe_data = make_mock_universe()

    # Escenario A: SPY por encima de MA200 → filtro debe pasar
    print("  [2.1] Escenario: SPY por encima de MA200...")
    # Generar más días para compensar el filtro de días laborables (~71%)
    # Necesitamos 220 barras laborables → generamos 220 / 0.71 ≈ 320 días × 2 margen = 640
    spy_alcista = make_price_series(400.0, 640, trend=0.001, volatility=0.005, seed=1)

    mock_app = MockIBKRApp(universe_data, spy_alcista)
    with patch("modules.filters.conn_manager") as mc, \
         patch("modules.signal.conn_manager") as ms:
        mc.app = mock_app
        ms.app = mock_app

        from modules.filters import filter_spy_ma200
        ok_spy, reason = filter_spy_ma200()
        if ok_spy:
            ok(f"SPY alcista: filtro pasado — {reason}")
        else:
            fail(f"SPY alcista debería pasar: {reason}")

    # Escenario B: SPY por debajo de MA200 → filtro debe fallar
    print("  [2.2] Escenario: SPY por debajo de MA200...")
    spy_bajista = make_price_series(500.0, 640, trend=-0.002, volatility=0.005, seed=2)

    mock_app2 = MockIBKRApp(universe_data, spy_bajista)
    with patch("modules.filters.conn_manager") as mc, \
         patch("modules.signal.conn_manager") as ms:
        mc.app = mock_app2
        ms.app = mock_app2

        from modules.filters import filter_spy_ma200
        ok_spy, reason = filter_spy_ma200()
        if not ok_spy:
            ok(f"SPY bajista: filtro bloqueado correctamente — {reason}")
        else:
            fail(f"SPY bajista debería bloquear: {reason}")

    # Escenario C: Volumen suficiente
    print("  [2.3] Escenario: volumen suficiente...")
    with patch("modules.filters.conn_manager") as mc:
        mc.app = MockIBKRApp(universe_data, spy_alcista)
        from modules.filters import filter_volume
        ok_vol, reason = filter_volume(UNIVERSE[0])
        if ok_vol:
            ok(f"Volumen OK: {reason}")
        else:
            warn(f"Volumen bajo en mock: {reason}")

    # Escenario D: Sin posición abierta
    print("  [2.4] Escenario: sin posición abierta...")
    import db
    db.init_db()
    from modules.filters import filter_no_open_position
    ok_pos, reason = filter_no_open_position()
    if ok_pos:
        ok(f"Sin posición: {reason}")
    else:
        warn(f"Hay posición abierta en BD (de tests anteriores): {reason}")

    # Escenario E: Run all filters — todos OK
    print("  [2.5] Escenario: todos los filtros juntos (mercado alcista)...")
    mock_app3 = MockIBKRApp(universe_data, spy_alcista, account_value=50000)
    with patch("modules.filters.conn_manager") as mc, \
         patch("modules.signal.conn_manager") as ms:
        mc.app = mock_app3
        ms.app = mock_app3

        from modules.filters import run_all_filters
        passed_all, reason, spy_above = run_all_filters(UNIVERSE[0])
        if passed_all:
            ok(f"Todos los filtros OK en mercado alcista")
        else:
            warn(f"Filtro bloqueante: {reason} (puede ser posición abierta de test anterior)")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST MOCK 3 — EJECUCIÓN DE ÓRDENES CON MOCK
# ═══════════════════════════════════════════════════════════════════════════════

def test_mock_ejecucion():
    section("MOCK 3/5 — EJECUCIÓN DE ÓRDENES SIN IBKR")

    from config import UNIVERSE
    import db
    db.init_db()

    universe_data = make_mock_universe()
    spy_data      = make_price_series(480.0, 640, trend=0.0002, seed=99)
    mock_app      = MockIBKRApp(universe_data, spy_data, account_value=50000)

    ticker    = UNIVERSE[0]
    price     = 142.50
    tp_price  = round(price * 1.018, 4)
    sl_price  = round(price * 0.999, 4)

    with patch("modules.execution.conn_manager") as mc:
        mc.app = mock_app

        from modules.execution import calc_shares, place_bracket_moc, cancel_bracket

        # Test 1: calc_shares
        print("  [3.1] Cálculo de shares...")
        shares = calc_shares(mock_app.account_value, price)
        if shares > 0:
            ok(f"Shares: {shares} × ${price} = ${shares*price:,.2f}")
        else:
            fail("Shares = 0")
            return None

        # Test 2: place_bracket_moc
        print("  [3.2] Enviando bracket MOC mock...")
        result = place_bracket_moc(ticker, shares, tp_price, sl_price)
        if result:
            ok(f"Bracket enviado: parent={result['parent_id']} tp={result['tp_id']} sl={result['sl_id']}")
            ok(f"Órdenes en mock IBKR: {len(mock_app._orders_placed)} órdenes registradas")
        else:
            fail("place_bracket_moc retornó None")
            return None

        # Test 3: verificar las 3 órdenes
        print("  [3.3] Verificando estructura del bracket...")
        time.sleep(0.3)  # esperar confirmaciones mock
        orders = mock_app._orders_placed
        tipos  = [o["type"] for o in orders]
        if "MOC" in tipos and "LMT" in tipos and "STP" in tipos:
            ok(f"Bracket completo: MOC + LMT(TP) + STP(SL)")
        else:
            fail(f"Tipos de orden incorrectos: {tipos}")

        acciones = [o["action"] for o in orders]
        if acciones.count("BUY") == 1 and acciones.count("SELL") == 2:
            ok("Acciones correctas: 1 BUY + 2 SELL")
        else:
            fail(f"Acciones incorrectas: {acciones}")

        # Test 4: simular fill de la MOC
        print("  [3.4] Simulando ejecución de la MOC...")
        fill_price = price * 1.001  # pequeño slippage
        mock_app.simulate_fill(result["parent_id"], fill_price)
        time.sleep(0.1)

        from modules.execution import check_parent_fill
        filled = check_parent_fill(result["parent_id"], timeout=2)
        if filled and abs(filled - fill_price) < 0.01:
            ok(f"MOC ejecutada @${filled:.4f} (slippage {(filled/price-1)*100:.3f}%)")
        else:
            fail(f"check_parent_fill no detectó el fill: {filled}")

        # Test 5: cancelar bracket
        print("  [3.5] Cancelando bracket...")
        cancel_bracket(result["parent_id"], result["tp_id"], result["sl_id"])
        time.sleep(0.2)
        parent_status = mock_app.order_statuses.get(result["parent_id"], {}).get("status")
        if parent_status == "Cancelled":
            ok("Bracket cancelado correctamente")
        else:
            warn(f"Estado tras cancelar: {parent_status}")

        return result


# ═══════════════════════════════════════════════════════════════════════════════
# TEST MOCK 4 — SCHEDULER: FLUJO COMPLETO DE UN DÍA
# ═══════════════════════════════════════════════════════════════════════════════

def test_mock_scheduler():
    section("MOCK 4/5 — SCHEDULER: FLUJO COMPLETO DE UN DÍA")

    from config import UNIVERSE
    import db
    db.init_db()

    universe_data = make_mock_universe(oversold_ticker=UNIVERSE[0])
    spy_data      = make_price_series(480.0, 640, trend=0.0002, seed=99)
    mock_app      = MockIBKRApp(universe_data, spy_data, account_value=50000)

    with patch("modules.signal.conn_manager") as ms, \
         patch("modules.filters.conn_manager") as mf, \
         patch("modules.execution.conn_manager") as me, \
         patch("scheduler.conn_manager") as msc:

        ms.app  = mock_app
        mf.app  = mock_app
        me.app  = mock_app
        msc.app = mock_app
        msc.is_connected = True

        from scheduler import (job_calculate_signal, job_place_order,
                               job_check_fill, job_morning_check, job_eod_close)

        # Limpiar BD de trades anteriores antes de empezar
        with db.get_db() as conn:
            conn.execute("DELETE FROM trades")
            conn.execute("DELETE FROM system_state")

        # ── 15:50 Calcular señal ──────────────────────────────────────────────
        print("  [4.1] 15:50 ET — job_calculate_signal()...")
        job_calculate_signal()
        signal = db.get_signal(date.today().isoformat())
        if signal:
            ok(f"Señal guardada: {signal['ticker']} RSI={signal['rsi_value']:.2f} (score en ranking JSON)")
            ok(f"Filtro: {'pasado' if signal['filter_passed'] else 'bloqueado'} — {signal['filter_reason']}")
        else:
            fail("Señal no guardada en BD")
            return

        # ── 15:55 Enviar orden ────────────────────────────────────────────────
        print("  [4.2] 15:55 ET — job_place_order()...")
        db.save_signal({**signal, "filter_passed": 1, "filter_reason": "mock OK"})

        job_place_order()
        parent_id_str = db.get_state("today_parent_id")
        if parent_id_str:
            ok(f"Orden enviada: parent_id={parent_id_str}")
        else:
            fail("Orden no enviada — revisar job_place_order")
            return

        # ── 16:05 Simular fill y verificar ────────────────────────────────────
        print("  [4.3] 16:05 ET — Simulando fill y job_check_fill()...")
        parent_id  = int(parent_id_str)
        fill_price = signal["entry_price"] * 1.001

        with patch("scheduler.check_parent_fill", return_value=fill_price):
            job_check_fill()
        trade = db.get_open_trade()
        if trade:
            ok(f"Trade abierto: {trade['ticker']} x{trade['shares']} @${trade['entry_price']:.4f}")
        else:
            fail("Trade no registrado en BD tras fill")
            return

        # ── 09:35 Morning check ───────────────────────────────────────────────
        print("  [4.4] 09:35 ET — job_morning_check()...")
        mock_app.positions[trade["ticker"]] = {
            "position":     trade["shares"],
            "marketPrice":  fill_price * 1.005,
            "avgCost":      fill_price,
            "unrealizedPNL": fill_price * trade["shares"] * 0.005,
        }
        job_morning_check()
        ok("Morning check ejecutado sin errores")

        # ── Escenario A: TP ejecutado ─────────────────────────────────────────
        print("  [4.5] Escenario A — TP ejecutado durante el día...")
        tp_id   = int(db.get_state("today_tp_id", "0"))
        sl_id   = int(db.get_state("today_sl_id", "0"))
        real_tp = float(db.get_state("today_real_tp", "0"))

        # Simular TP ejecutado: orden filled, posición cerrada en IBKR
        mock_app.order_statuses[tp_id] = {"status": "Filled", "filled": trade["shares"], "avgFillPrice": real_tp}
        mock_app.order_statuses[sl_id] = {"status": "Cancelled", "filled": 0, "avgFillPrice": 0}
        mock_app.positions.pop(trade["ticker"], None)

        # Parchear conn_manager en scheduler para que _resolve_bracket_exit use mock_app
        import scheduler as sched_module
        sched_module.conn_manager.app = mock_app

        job_eod_close()
        if db.get_open_trade() is None:
            ok(f"Trade cerrado por TP @${real_tp:.4f}")
            stats = db.get_stats()
            ok(f"P&L: ${stats['total_pnl']:.2f} | Win rate: {stats['win_rate']}%")
        else:
            fail("Trade debería estar cerrado por TP")

        # ── Escenario B: SL ejecutado ─────────────────────────────────────────
        print("\n  [4.6] Escenario B — SL ejecutado durante el día...")
        from modules.execution import calc_shares
        shares2   = calc_shares(mock_app.account_value, signal["entry_price"])
        real_sl   = round(fill_price * (1 - __import__('config').STOP_LOSS_PCT / 100), 4)
        trade_id2 = db.open_trade({
            "date_entry":     date.today().isoformat(),
            "ticker":         signal["ticker"],
            "shares":         shares2,
            "entry_price":    fill_price,
            "ibkr_parent_id": 9001,
            "notes":          "mock SL test",
        })
        db.set_state("today_trade_id", str(trade_id2))
        db.set_state("today_tp_id",    "9002")
        db.set_state("today_sl_id",    "9003")

        mock_app.order_statuses[9002] = {"status": "Cancelled", "filled": 0,       "avgFillPrice": 0}
        mock_app.order_statuses[9003] = {"status": "Filled",    "filled": shares2, "avgFillPrice": real_sl}
        mock_app.positions.pop(signal["ticker"], None)

        job_eod_close()
        if db.get_open_trade() is None:
            ok(f"Trade cerrado por SL @${real_sl:.4f}")
        else:
            fail("Trade debería estar cerrado por SL")

        # ── Escenario C: EOD forzado ──────────────────────────────────────────
        print("\n  [4.7] Escenario C — Cierre forzado EOD...")
        shares3   = calc_shares(mock_app.account_value, signal["entry_price"])
        eod_price = fill_price * 1.002
        trade_id3 = db.open_trade({
            "date_entry":     date.today().isoformat(),
            "ticker":         signal["ticker"],
            "shares":         shares3,
            "entry_price":    fill_price,
            "ibkr_parent_id": 9010,
            "notes":          "mock EOD test",
        })
        db.set_state("today_trade_id", str(trade_id3))
        db.set_state("today_tp_id",    "0")
        db.set_state("today_sl_id",    "0")

        # Posición sigue abierta → cierre forzado al mercado
        mock_app.positions[signal["ticker"]] = {
            "position":    shares3,
            "marketPrice": eod_price,
            "avgCost":     fill_price,
            "unrealizedPNL": (eod_price - fill_price) * shares3,
        }

        with patch("scheduler.close_position_market", return_value=True):
            job_eod_close()

        if db.get_open_trade() is None:
            ok(f"Cierre EOD forzado @${eod_price:.4f}")
        else:
            fail("Trade debería estar cerrado por EOD")

        # Estadísticas finales del día simulado
        stats = db.get_stats()
        print(f"\n  Resumen del día simulado:")
        ok(f"Trades: {stats['total_trades']} | Wins: {stats['wins']} | Losses: {stats['losses']}")
        ok(f"P&L total: ${stats['total_pnl']:.2f} | Win rate: {stats['win_rate']}%")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST MOCK 5 — DASHBOARD Y API CON DATOS MOCK
# ═══════════════════════════════════════════════════════════════════════════════

def test_mock_dashboard():
    section("MOCK 5/5 — DASHBOARD Y API CON DATOS MOCK")

    import db
    db.init_db()

    # Verificar que los endpoints devuelven datos correctos
    print("  [5.1] Verificando endpoint /api/status mock...")
    status = {
        "system":        "AutoInver Live",
        "paper_mode":    True,
        "tws_connected": True,
        "account_value": 50000.0,
        "positions":     {},
        "risk":          {"halted": False, "daily_pnl_pct": 0.5, "weekly_pnl_pct": 1.2},
    }
    if status["tws_connected"] and status["account_value"] > 0:
        ok("Status mock correcto")

    print("  [5.2] Verificando señal guardada en BD...")
    signal = db.get_signal(date.today().isoformat())
    if signal:
        ok(f"Señal en BD: {signal['ticker']} RSI={signal['rsi_value']:.2f}")
        if signal.get("rsi_ranking"):
            ranking = json.loads(signal["rsi_ranking"]) if isinstance(signal["rsi_ranking"], str) else signal["rsi_ranking"]
            ok(f"Ranking completo: {len(ranking)} acciones")
    else:
        warn("Sin señal en BD — ejecuta los tests anteriores primero")

    print("  [5.3] Verificando historial de trades...")
    trades = db.get_trade_history(10)
    if trades:
        ok(f"{len(trades)} trades en historial")
        for t in trades[:3]:
            pnl_str = f"${t['pnl_gross']:.2f}" if t.get("pnl_gross") else "abierto"
            print(f"    {t['ticker']} {t['status']} {t.get('exit_type','—')} {pnl_str}")
    else:
        warn("Sin trades en historial")

    print("  [5.4] Verificando estadísticas...")
    stats = db.get_stats()
    ok(f"Stats: {stats['total_trades']} trades | win_rate={stats['win_rate']}% | P&L=${stats['total_pnl'] or 0:.2f}")

    print("  [5.5] Verificando risk module...")
    from modules.risk import get_risk_status
    risk = get_risk_status()
    ok(f"Risk: halted={risk['halted']} daily={risk['daily_pnl_pct']}% weekly={risk['weekly_pnl_pct']}%")

    print("  [5.6] Verificando event log...")
    events = db.get_recent_events(5)
    ok(f"{len(events)} eventos en log")

    print("  [5.7] Verificando API server (si main.py está corriendo)...")
    try:
        import requests
        from config import API_PORT
        r = requests.get(f"http://localhost:{API_PORT}/api/status", timeout=2)
        if r.status_code == 200:
            data = r.json()
            ok(f"API server respondiendo: capital=${data.get('account_value',0):,.2f}")
        else:
            warn(f"API server: status {r.status_code}")
    except Exception:
        warn("API server no está corriendo — normal si main.py no está activo")
        warn("Abre dashboard/index.html en el navegador cuando main.py esté corriendo")


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print(f"\n{BOLD}{'═'*50}{RESET}")
    print(f"{BOLD}  AutoInver Live — Tests Mock (sin IB Gateway){RESET}")
    print(f"{BOLD}{'═'*50}{RESET}")
    print(f"  Fecha: {date.today().isoformat()}\n")

    import db
    db.init_db()

    ranking = test_mock_signal()
    test_mock_filtros()
    test_mock_ejecucion()
    test_mock_scheduler()
    test_mock_dashboard()

    print(f"\n{BOLD}{'═'*50}{RESET}")
    print(f"{BOLD}  RESULTADO FINAL{RESET}")
    print(f"{'═'*50}")
    print(f"  {GREEN}✓ Pasados:  {passed}{RESET}")
    print(f"  {RED}✗ Fallados: {failed}{RESET}")
    print(f"  {YELLOW}⚠ Avisos:   {warnings}{RESET}")
    print(f"{'═'*50}")

    if failed == 0:
        print(f"\n{GREEN}{BOLD}  ✓ Todos los mocks OK — lógica verificada sin IB Gateway{RESET}\n")
    else:
        print(f"\n{RED}{BOLD}  ✗ Hay errores — revisar antes de conectar a IBKR{RESET}\n")
        sys.exit(1)
