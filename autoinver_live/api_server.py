# =============================================================================
# AutoInver Live — api_server.py
# Flask REST API para el dashboard. Todos los endpoints del frontend.
# =============================================================================

import json
import logging
from datetime import date
from flask import Flask, jsonify, request
from flask_cors import CORS

from config import API_HOST, API_PORT, PAPER_MODE, UNIVERSE, TAKE_PROFIT_PCT, STOP_LOSS_PCT
import db
from modules.connection import conn_manager
from modules.risk import get_risk_status, reset_risk_halt
from modules.execution import close_position_market

logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)  # Permitir llamadas desde el dashboard HTML


# ─── /api/status ──────────────────────────────────────────────────────────────

@app.route("/api/status")
def api_status():
    """Estado general del sistema."""
    ibkr_app = conn_manager.app
    connected = conn_manager.is_connected

    account_value = ibkr_app.account_value if ibkr_app else 0
    positions     = dict(ibkr_app.positions) if ibkr_app else {}

    return jsonify({
        "system":    "AutoInver Live",
        "paper_mode": PAPER_MODE,
        "tws_connected": connected,
        "account_value": account_value,
        "virtual_capital": db.get_virtual_capital(),
        "positions":   positions,
        "timestamp":   date.today().isoformat(),
        "risk":        get_risk_status(),
        "reconciliation_needed": db.get_state("reconciliation_needed", ""),
    })


# ─── /api/signal ──────────────────────────────────────────────────────────────

@app.route("/api/signal")
def api_signal():
    """Señal del día actual con ranking completo de RSI."""
    date_str = request.args.get("date", date.today().isoformat())
    signal = db.get_signal(date_str)

    if not signal:
        return jsonify({"error": f"Sin señal para {date_str}"}), 404

    # Parsear el ranking JSON
    if signal.get("rsi_ranking"):
        try:
            signal["rsi_ranking"] = json.loads(signal["rsi_ranking"])
        except (json.JSONDecodeError, TypeError):
            pass

    return jsonify(signal)


@app.route("/api/signals/recent")
def api_signals_recent():
    """Últimas N señales."""
    n = int(request.args.get("n", 20))
    signals = db.get_recent_signals(n)
    for s in signals:
        if s.get("rsi_ranking"):
            try:
                s["rsi_ranking"] = json.loads(s["rsi_ranking"])
            except (json.JSONDecodeError, TypeError):
                pass
    return jsonify(signals)


# ─── /api/position ────────────────────────────────────────────────────────────

@app.route("/api/position")
def api_position():
    """Posición actualmente abierta."""
    trade = db.get_open_trade()
    if not trade:
        return jsonify({"open": False})

    # Enriquecer con precio actual de IBKR si está disponible
    ibkr_app = conn_manager.app
    if ibkr_app:
        pos = ibkr_app.positions.get(trade["ticker"], {})
        trade["current_price"]   = pos.get("marketPrice", trade["entry_price"])
        trade["unrealized_pnl"]  = pos.get("unrealizedPNL", 0)
    else:
        trade["current_price"]  = trade["entry_price"]
        trade["unrealized_pnl"] = 0

    # Agregar TP/SL actuales
    trade["tp_price"] = float(db.get_state("today_real_tp", "0") or 0)
    trade["sl_price"] = float(db.get_state("today_real_sl", "0") or 0)

    return jsonify({"open": True, "trade": trade})


# ─── /api/trades ──────────────────────────────────────────────────────────────

@app.route("/api/trades")
def api_trades():
    """Historial de trades."""
    n = int(request.args.get("n", 50))
    return jsonify(db.get_trade_history(n))


@app.route("/api/trades/stats")
def api_stats():
    """Estadísticas acumuladas."""
    return jsonify(db.get_stats())


# ─── /api/orders ──────────────────────────────────────────────────────────────

@app.route("/api/orders")
def api_orders():
    """Órdenes del día."""
    date_str = request.args.get("date", date.today().isoformat())
    return jsonify(db.get_open_orders(date_str))


# ─── /api/risk ────────────────────────────────────────────────────────────────

@app.route("/api/risk")
def api_risk():
    return jsonify(get_risk_status())


@app.route("/api/risk/reset", methods=["POST"])
def api_risk_reset():
    """Reiniciar el halt de riesgo (requiere confirmación manual)."""
    reset_risk_halt()
    return jsonify({"ok": True, "message": "Risk halt reiniciado"})


# ─── /api/events ──────────────────────────────────────────────────────────────

@app.route("/api/events")
def api_events():
    """Log de eventos recientes."""
    n = int(request.args.get("n", 50))
    return jsonify(db.get_recent_events(n))


# ─── /api/config ──────────────────────────────────────────────────────────────

@app.route("/api/config")
def api_config():
    """Configuración actual del sistema."""
    return jsonify({
        "universe":       UNIVERSE,
        "rsi_period":     10,
        "take_profit_pct": TAKE_PROFIT_PCT,
        "stop_loss_pct":  STOP_LOSS_PCT,
        "paper_mode":     PAPER_MODE,
        "filters": {
            "spy_ma200":   __import__("config").FILTER_SPY_MA200,
            "earnings":    __import__("config").FILTER_EARNINGS,
            "min_volume":  __import__("config").FILTER_MIN_VOLUME,
        }
    })


# ─── /api/manual ──────────────────────────────────────────────────────────────

@app.route("/api/manual/close", methods=["POST"])
def api_manual_close():
    """Cierre manual de la posición abierta."""
    trade = db.get_open_trade()
    if not trade:
        return jsonify({"error": "Sin posición abierta"}), 400

    success = close_position_market(trade["ticker"], trade["shares"])
    if success:
        return jsonify({"ok": True, "message": f"Cierre al mercado enviado: {trade['ticker']}"})
    else:
        return jsonify({"error": "Error enviando orden de cierre"}), 500


@app.route("/api/manual/signal", methods=["POST"])
def api_manual_signal():
    """Recalcular señal manualmente (para testing)."""
    from modules.signal import compute_and_save_signal
    from modules.filters import run_all_filters

    result = compute_and_save_signal()
    if result is None:
        return jsonify({"error": "Error calculando señal"}), 500

    passed, reason, spy_above = run_all_filters(result["selected"])
    return jsonify({
        "signal": result,
        "filter_passed": passed,
        "filter_reason": reason,
        "spy_above_ma200": spy_above,
    })


# ─── INICIO ───────────────────────────────────────────────────────────────────

def start_api():
    """Arrancar el servidor Flask."""
    logger.info(f"API server iniciando en {API_HOST}:{API_PORT}")
    app.run(host=API_HOST, port=API_PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    db.init_db()
    start_api()
