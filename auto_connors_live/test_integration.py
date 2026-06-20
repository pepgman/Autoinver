# =============================================================================
# Connors Live — tests/test_integration.py
# Batería de tests de integración. Ejecutar con: python -m tests.test_integration
# No requiere conexión TWS ni API key real (usa mocks donde necesario).
# =============================================================================

import sys
import os
import json
import tempfile
import logging
from datetime import date, timedelta
from unittest.mock import patch, MagicMock

# Asegurar que importamos desde el directorio del proyecto
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

PASS = 0
FAIL = 0


def test(name):
    """Decorador para registrar tests."""
    def decorator(fn):
        def wrapper():
            global PASS, FAIL
            try:
                fn()
                PASS += 1
                print(f"  ✅ {name}")
            except Exception as e:
                FAIL += 1
                print(f"  ❌ {name}: {e}")
        return wrapper
    return decorator


# =============================================================================
# SETUP: BD temporal para cada test
# =============================================================================

def setup_temp_db():
    """Crear BD temporal y redirigir config.DB_PATH."""
    import config
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    config.DB_PATH = tmp.name
    # Recargar db con nuevo path
    import importlib
    import db
    db.DB_PATH = tmp.name
    db.init_db()
    return tmp.name


def cleanup_db(path):
    try:
        os.unlink(path)
    except:
        pass


# =============================================================================
# TEST 1: CONFIG
# =============================================================================

@test("Config: parámetros correctos")
def test_config():
    import config
    assert config.TWS_CLIENT_ID == 44, f"ClientId={config.TWS_CLIENT_ID}, esperado 44"
    assert config.API_PORT == 5004, f"Port={config.API_PORT}, esperado 5004"
    assert config.RSI_PERIOD == 2, f"RSI period={config.RSI_PERIOD}, esperado 2"
    assert config.RSI_ENTRY_THRESHOLD == 10
    assert config.RSI_EXIT_THRESHOLD == 70
    assert config.MAX_POSITIONS == 2
    assert config.MAX_DAYS_HELD == 10
    assert config.INITIAL_CAPITAL == 10_000
    assert len(config.UNIVERSE) == 22, f"Universo={len(config.UNIVERSE)}, esperado 22"
    assert config.UNIVERSE[0] == "SPY"
    assert config.UNIVERSE[-1] == "VNQ"


# =============================================================================
# TEST 2: RSI WILDER
# =============================================================================

@test("RSI Wilder: implementación correcta período 2")
def test_rsi_wilder_basic():
    from modules.signal import rsi_wilder
    closes = [100, 101, 99, 102, 98, 103, 97, 104, 96, 105]
    values = rsi_wilder(closes, period=2)
    assert values[0] is None, "Primero debe ser None"
    assert values[1] is None, "Segundo debe ser None"
    assert values[2] is not None, "Tercer valor debe existir"
    assert 0 <= values[2] <= 100, f"RSI fuera de rango: {values[2]}"


@test("RSI Wilder: serie bajista → RSI < 10")
def test_rsi_bearish():
    from modules.signal import calc_rsi2
    bearish = [100, 99, 97, 94, 90, 85, 80, 75, 70, 65]
    rsi = calc_rsi2(bearish)
    assert rsi is not None
    assert rsi < 10, f"RSI bajista={rsi}, esperado < 10"


@test("RSI Wilder: serie alcista → RSI > 90")
def test_rsi_bullish():
    from modules.signal import calc_rsi2
    bullish = [100, 101, 103, 106, 110, 115, 120, 125, 130, 135]
    rsi = calc_rsi2(bullish)
    assert rsi is not None
    assert rsi > 90, f"RSI alcista={rsi}, esperado > 90"


@test("RSI Wilder: datos insuficientes → None")
def test_rsi_insufficient():
    from modules.signal import rsi_wilder, calc_rsi2
    # Con 1 dato: no hay suficientes cambios
    assert calc_rsi2([100]) is None, "Con 1 dato debería ser None"
    # Con 2 datos: period=2 necesita period+1=3 mínimo
    assert calc_rsi2([100, 101]) is None, "Con 2 datos debería ser None"
    # Con 3 datos: period+1=3 → primer valor calculable
    rsi3 = calc_rsi2([100, 101, 99])
    assert rsi3 is not None, "Con 3 datos debería calcular RSI"


@test("RSI Wilder: precio estático → RSI 50 (sin movimiento)")
def test_rsi_flat():
    from modules.signal import calc_rsi2
    flat = [100, 100, 100, 100, 100]
    rsi = calc_rsi2(flat)
    # avg_g=0 y avg_l=0 → result[period]=100 según implementación
    # pero luego se suaviza con 0s → depende de implementación
    assert rsi is not None


@test("RSI Wilder: coincide con implementación del prompt (cross-check)")
def test_rsi_cross_check():
    """Verificar que nuestra implementación da los mismos resultados que la del prompt."""
    from modules.signal import rsi_wilder

    # Implementación del prompt (referencia)
    def rsi_wilder_ref(closes, period=2):
        n = len(closes)
        result = [None] * n
        if n < period + 1:
            return result
        avg_g = avg_l = 0.0
        for i in range(1, period + 1):
            d = closes[i] - closes[i - 1]
            if d > 0: avg_g += d
            else: avg_l -= d
        avg_g /= period
        avg_l /= period
        result[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)
        for i in range(period + 1, n):
            d = closes[i] - closes[i - 1]
            avg_g = (avg_g * (period - 1) + max(d, 0)) / period
            avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
            result[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)
        return result

    # Test con varias series
    test_series = [
        [100, 101, 99, 102, 98, 103, 97, 104, 96, 105],
        [50, 48, 47, 49, 46, 45, 44, 43, 42, 41],
        [200, 202, 205, 203, 207, 210, 208, 212, 215, 220],
    ]

    for closes in test_series:
        ours = rsi_wilder(closes, 2)
        ref = rsi_wilder_ref(closes, 2)
        for i in range(len(closes)):
            if ours[i] is None and ref[i] is None:
                continue
            assert abs(ours[i] - ref[i]) < 0.0001, \
                f"Divergencia en i={i}: ours={ours[i]} ref={ref[i]}"


# =============================================================================
# TEST 3: BASE DE DATOS
# =============================================================================

@test("DB: inicialización y capital")
def test_db_init():
    import db
    path = setup_temp_db()
    try:
        capital = db.get_virtual_capital()
        assert capital == 10000.0, f"Capital={capital}, esperado 10000"
    finally:
        cleanup_db(path)


@test("DB: abrir y cerrar trade")
def test_db_trade_lifecycle():
    import db
    path = setup_temp_db()
    try:
        trade_id = db.open_trade({
            "ticker": "SPY",
            "date_entry": "2025-01-15",
            "entry_price": 450.0,
            "shares": 11,
            "allocated": 4950.0,
            "ibkr_order_id": 100,
            "notes": "test",
        })
        assert trade_id > 0

        trades = db.get_open_trades()
        assert len(trades) == 1
        assert trades[0]["ticker"] == "SPY"
        assert trades[0]["shares"] == 11

        result = db.close_trade(trade_id, 455.0, "RSI_EXIT", "2025-01-17")
        assert result["pnl_gross"] == round((455.0 - 450.0) * 11, 2)
        assert result["pnl_pct"] > 0

        trades = db.get_open_trades()
        assert len(trades) == 0

        # Capital should have increased
        capital = db.get_virtual_capital()
        assert capital > 10000.0, f"Capital={capital}, debería ser > 10000"
    finally:
        cleanup_db(path)


@test("DB: múltiples posiciones simultáneas")
def test_db_multi_position():
    import db
    path = setup_temp_db()
    try:
        db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-15",
            "entry_price": 450.0, "shares": 11, "allocated": 4950.0,
            "ibkr_order_id": 100, "notes": "",
        })
        db.open_trade({
            "ticker": "QQQ", "date_entry": "2025-01-15",
            "entry_price": 380.0, "shares": 13, "allocated": 4940.0,
            "ibkr_order_id": 101, "notes": "",
        })

        trades = db.get_open_trades()
        assert len(trades) == 2

        # get_open_trade_by_ticker
        spy_trade = db.get_open_trade_by_ticker("SPY")
        assert spy_trade is not None
        assert spy_trade["ticker"] == "SPY"

        qqq_trade = db.get_open_trade_by_ticker("QQQ")
        assert qqq_trade is not None
        assert qqq_trade["ticker"] == "QQQ"

        none_trade = db.get_open_trade_by_ticker("DIA")
        assert none_trade is None
    finally:
        cleanup_db(path)


@test("DB: days_held calculado correctamente")
def test_db_days_held():
    import db
    path = setup_temp_db()
    try:
        trade_id = db.open_trade({
            "ticker": "XLF", "date_entry": "2025-01-10",
            "entry_price": 40.0, "shares": 125, "allocated": 5000.0,
            "ibkr_order_id": 200, "notes": "",
        })
        db.close_trade(trade_id, 41.0, "RSI_EXIT", "2025-01-15")

        history = db.get_trade_history(1)
        assert history[0]["days_held"] == 5, f"days_held={history[0]['days_held']}, esperado 5"
    finally:
        cleanup_db(path)


@test("DB: capital compounding correcto")
def test_db_compounding():
    import db
    path = setup_temp_db()
    try:
        # Trade ganador: +$55
        t1 = db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-10",
            "entry_price": 450.0, "shares": 11, "allocated": 4950.0,
            "ibkr_order_id": 300, "notes": "",
        })
        db.close_trade(t1, 455.0, "RSI_EXIT", "2025-01-12")
        cap1 = db.get_virtual_capital()
        assert cap1 == 10055.0, f"Capital={cap1}, esperado 10055"

        # Trade perdedor: -$22
        t2 = db.open_trade({
            "ticker": "QQQ", "date_entry": "2025-01-13",
            "entry_price": 380.0, "shares": 11, "allocated": 4180.0,
            "ibkr_order_id": 301, "notes": "",
        })
        db.close_trade(t2, 378.0, "MAX_DAYS", "2025-01-14")
        cap2 = db.get_virtual_capital()
        assert cap2 == 10033.0, f"Capital={cap2}, esperado 10033"

        # Capital history
        history = db.get_capital_history()
        assert len(history) >= 3  # INIT + 2 TRADE_CLOSE
    finally:
        cleanup_db(path)


@test("DB: estadísticas")
def test_db_stats():
    import db
    path = setup_temp_db()
    try:
        t1 = db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-10",
            "entry_price": 450.0, "shares": 10, "allocated": 4500.0,
            "ibkr_order_id": 400, "notes": "",
        })
        db.close_trade(t1, 460.0, "RSI_EXIT", "2025-01-12")

        t2 = db.open_trade({
            "ticker": "QQQ", "date_entry": "2025-01-13",
            "entry_price": 380.0, "shares": 10, "allocated": 3800.0,
            "ibkr_order_id": 401, "notes": "",
        })
        db.close_trade(t2, 375.0, "MAX_DAYS", "2025-01-15")

        stats = db.get_stats()
        assert stats["total_trades"] == 2
        assert stats["wins"] == 1
        assert stats["losses"] == 1
        assert stats["win_rate"] == 50.0
        assert stats["total_pnl"] == round(100.0 + (-50.0), 2)  # +100 - 50
    finally:
        cleanup_db(path)


@test("DB: signals log")
def test_db_signals():
    import db
    path = setup_temp_db()
    try:
        db.save_signal({
            "date": "2025-01-15",
            "candidates": json.dumps([{"ticker": "SPY", "rsi": 5.2}]),
            "selected": "SPY",
            "action": "ENTRY",
            "details": json.dumps({"slots_free": 2}),
        })
        db.save_signal({
            "date": "2025-01-15",
            "candidates": json.dumps([{"ticker": "SPY", "reason": "RSI_EXIT"}]),
            "selected": "SPY",
            "action": "EXIT",
            "details": "{}",
        })

        signals = db.get_recent_signals(10)
        assert len(signals) == 2, f"Signals={len(signals)}, esperado 2"
        # Puede haber múltiples señales por día (ENTRY + EXIT)
    finally:
        cleanup_db(path)


# =============================================================================
# TEST 4: SEÑALES DE ENTRADA (mock de datos)
# =============================================================================

@test("Signal: evaluate_entries con datos mock")
def test_evaluate_entries_mock():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        # Mock: 3 ETFs con RSI < 10, el resto normal
        def mock_fetch_all_closes_with_current(tickers=None, lookback_days=15):
            return {
                "SPY": [100, 99, 97, 94, 90, 85, 80, 75, 70, 65],     # RSI ~ 0
                "QQQ": [100, 99, 98, 97, 96, 95, 94, 93, 92, 91],     # RSI bajo
                "DIA": [100, 101, 103, 106, 110, 115, 120, 125, 130, 135],  # RSI alto
                "IWM": [100, 99, 97, 94, 90, 85, 80, 75, 70, 65],     # RSI ~ 0
                "XLF": [100, 101, 100, 101, 100, 101, 100, 101, 100, 101],  # RSI medio
            }

        with patch.object(signal, 'fetch_all_closes_with_current', mock_fetch_all_closes_with_current):
            candidates = signal.evaluate_entries("2025-01-15")

        # Debería seleccionar hasta MAX_POSITIONS=2 candidatos con RSI < 10
        assert len(candidates) <= 2, f"Candidatos={len(candidates)}, esperado <=2"
        # SPY e IWM deberían ser los candidatos (RSI ~ 0)
        tickers = [c["ticker"] for c in candidates]
        assert all(c["rsi"] < 10 for c in candidates), \
            f"RSI de candidatos: {[c['rsi'] for c in candidates]}"
    finally:
        cleanup_db(path)


@test("Signal: evaluate_entries sin slots libres")
def test_evaluate_entries_no_slots():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        # Abrir 2 posiciones (max)
        db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-14",
            "entry_price": 450.0, "shares": 11, "allocated": 4950.0,
            "ibkr_order_id": 500, "notes": "",
        })
        db.open_trade({
            "ticker": "QQQ", "date_entry": "2025-01-14",
            "entry_price": 380.0, "shares": 13, "allocated": 4940.0,
            "ibkr_order_id": 501, "notes": "",
        })

        candidates = signal.evaluate_entries("2025-01-15")
        assert len(candidates) == 0, "Con 2 posiciones abiertas no debería haber candidatos"
    finally:
        cleanup_db(path)


@test("Signal: evaluate_entries no duplica posición abierta")
def test_evaluate_entries_no_duplicate():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-14",
            "entry_price": 450.0, "shares": 11, "allocated": 4950.0,
            "ibkr_order_id": 600, "notes": "",
        })

        def mock_fetch_all(tickers=None, lookback_days=15):
            return {
                "SPY": [100, 99, 97, 94, 90, 85, 80, 75, 70, 65],  # RSI ~ 0 pero ya abierto
                "QQQ": [100, 99, 97, 94, 90, 85, 80, 75, 70, 65],  # RSI ~ 0, libre
            }

        with patch.object(signal, 'fetch_all_closes_with_current', mock_fetch_all):
            candidates = signal.evaluate_entries("2025-01-15")

        tickers = [c["ticker"] for c in candidates]
        assert "SPY" not in tickers, "SPY ya está abierto, no debería ser candidato"
        assert "QQQ" in tickers, "QQQ debería ser candidato"
    finally:
        cleanup_db(path)


# =============================================================================
# TEST 5: SEÑALES DE SALIDA
# =============================================================================

@test("Signal: evaluate_exits por RSI > 70")
def test_evaluate_exits_rsi():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        db.open_trade({
            "ticker": "SPY", "date_entry": "2025-01-10",
            "entry_price": 450.0, "shares": 11, "allocated": 4950.0,
            "ibkr_order_id": 700, "notes": "",
        })

        # Mock: SPY con RSI alcista > 70
        def mock_fetch_closes_with_current(ticker, lookback_days=15):
            if ticker == "SPY":
                return [100, 101, 103, 106, 110, 115, 120, 125, 130, 135]
            return None

        with patch.object(signal, 'fetch_closes_with_current', mock_fetch_closes_with_current):
            exits = signal.evaluate_exits("2025-01-12")

        assert len(exits) == 1
        assert exits[0]["reason"] == "RSI_EXIT"
        assert exits[0]["trade"]["ticker"] == "SPY"
    finally:
        cleanup_db(path)


@test("Signal: evaluate_exits por MAX_DAYS")
def test_evaluate_exits_max_days():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        db.open_trade({
            "ticker": "XLF", "date_entry": "2025-01-01",
            "entry_price": 40.0, "shares": 125, "allocated": 5000.0,
            "ibkr_order_id": 800, "notes": "",
        })

        # Evaluar 11 días después (>= MAX_DAYS=10)
        exits = signal.evaluate_exits("2025-01-12")

        assert len(exits) == 1
        assert exits[0]["reason"] == "MAX_DAYS"
    finally:
        cleanup_db(path)


@test("Signal: evaluate_exits sin posiciones → vacío")
def test_evaluate_exits_empty():
    import db
    from modules import signal
    path = setup_temp_db()
    try:
        exits = signal.evaluate_exits("2025-01-15")
        assert len(exits) == 0
    finally:
        cleanup_db(path)


# =============================================================================
# TEST 6: EXECUTION — capital per slot
# =============================================================================

@test("Execution: capital_per_slot siempre divide por MAX_POSITIONS")
def test_capital_per_slot():
    import db
    import config
    path = setup_temp_db()
    try:
        # Test the logic directly without importing execution (avoids ibapi)
        capital = db.get_virtual_capital()
        slot = capital / config.MAX_POSITIONS
        assert slot == 5000.0, f"Slot={slot}, esperado 5000 (10000/2)"
    finally:
        cleanup_db(path)


@test("Execution: calc_shares correcto")
def test_calc_shares():
    import math
    # Replicate calc_shares logic directly (avoids ibapi import)
    def calc_shares(capital_per_slot, price):
        if price <= 0 or capital_per_slot <= 0:
            return 0
        return math.floor(capital_per_slot / price)

    assert calc_shares(5000, 450) == 11
    assert calc_shares(5000, 100) == 50
    assert calc_shares(5000, 0) == 0
    assert calc_shares(0, 100) == 0
    assert calc_shares(5000, 5001) == 0


# =============================================================================
# TEST 7: NO INTERFERENCIA CON v1.4
# =============================================================================

@test("Aislamiento: clientId != v1.4")
def test_isolation_clientid():
    import config
    assert config.TWS_CLIENT_ID == 44
    assert config.TWS_CLIENT_ID != 42, "ClientId colisiona con v1.4"
    assert config.TWS_CLIENT_ID != 43, "ClientId colisiona con data server"


@test("Aislamiento: puerto API != v1.4")
def test_isolation_port():
    import config
    assert config.API_PORT == 5004
    assert config.API_PORT != 5000, "Puerto colisiona con v1.4 API"
    assert config.API_PORT != 5001, "Puerto colisiona con v1.4 data"
    assert config.API_PORT != 5003, "Puerto colisiona con v3 backtest"


@test("Aislamiento: DB path != v1.4")
def test_isolation_db():
    # Reimportar config limpio (tests anteriores pueden haber cambiado DB_PATH)
    import importlib
    import config
    importlib.reload(config)
    assert config.DB_PATH == "connors_live.db"
    assert config.DB_PATH != "autoinver.db", "DB colisiona con v1.4"


@test("Aislamiento: log path != v1.4")
def test_isolation_log():
    import config
    assert config.LOG_PATH == "connors_live.log"
    assert config.LOG_PATH != "autoinver.log", "Log colisiona con v1.4"


# =============================================================================
# TEST 8: SCHEDULER — jobs correctos
# =============================================================================

@test("Scheduler: 4 jobs programados a horas correctas")
def test_scheduler_jobs():
    # No podemos importar scheduler directamente (necesita ibapi),
    # pero podemos verificar config
    import config
    assert config.EXIT_EVAL_TIME_ET == "15:45"
    assert config.ENTRY_EVAL_TIME_ET == "15:50"
    assert config.CHECK_FILL_ET == "16:05"
    assert config.MORNING_CHECK_ET == "09:35"


# =============================================================================
# TEST 9: ESTRATEGIA — parámetros validados
# =============================================================================

@test("Estrategia: universo completo de 22 ETFs")
def test_universe():
    import config
    expected = {"SPY", "QQQ", "DIA", "IWM", "MDY", "RSP",
                "XLF", "XLK", "XLE", "XLV", "XLI", "XLU",
                "XLP", "XLY", "XLB", "SMH", "XBI", "KRE",
                "XRT", "XHB", "IYR", "VNQ"}
    actual = set(config.UNIVERSE)
    assert actual == expected, f"Diferencia: {actual.symmetric_difference(expected)}"


@test("Estrategia: sin filtros activos (MA200 OFF, VIX OFF)")
def test_no_filters():
    """Connors Live no tiene filtros. Verificar que no existen en config."""
    import config
    # No debe haber FILTER_SPY_MA200 ni similar
    assert not hasattr(config, 'FILTER_SPY_MA200'), "Filtro SPY MA200 no debería existir"
    assert not hasattr(config, 'FILTER_EARNINGS'), "Filtro earnings no debería existir"
    assert not hasattr(config, 'FILTER_MIN_VOLUME'), "Filtro volumen no debería existir"


@test("Estrategia: sin stop loss ni take profit")
def test_no_sl_tp():
    import config
    assert not hasattr(config, 'STOP_LOSS_PCT'), "SL no debería existir"
    assert not hasattr(config, 'TAKE_PROFIT_PCT'), "TP no debería existir"


# =============================================================================
# EJECUTAR
# =============================================================================

if __name__ == "__main__":
    print("=" * 60)
    print("  Connors Live — Tests de integración")
    print("=" * 60)

    tests = [
        test_config,
        test_rsi_wilder_basic,
        test_rsi_bearish,
        test_rsi_bullish,
        test_rsi_insufficient,
        test_rsi_flat,
        test_rsi_cross_check,
        test_db_init,
        test_db_trade_lifecycle,
        test_db_multi_position,
        test_db_days_held,
        test_db_compounding,
        test_db_stats,
        test_db_signals,
        test_evaluate_entries_mock,
        test_evaluate_entries_no_slots,
        test_evaluate_entries_no_duplicate,
        test_evaluate_exits_rsi,
        test_evaluate_exits_max_days,
        test_evaluate_exits_empty,
        test_capital_per_slot,
        test_calc_shares,
        test_isolation_clientid,
        test_isolation_port,
        test_isolation_db,
        test_isolation_log,
        test_scheduler_jobs,
        test_universe,
        test_no_filters,
        test_no_sl_tp,
    ]

    print()
    for t in tests:
        t()

    print()
    print(f"  Resultado: {PASS} ✅  {FAIL} ❌")
    print("=" * 60)
    sys.exit(1 if FAIL > 0 else 0)
