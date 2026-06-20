# =============================================================================
# Connors Live — api_server.py
# Flask API en puerto 5004. Dashboard para monitorizar la estrategia RSI(2).
# =============================================================================

import os
import json
import logging
from datetime import date
from flask import Flask, jsonify, request, send_from_directory

from config import (API_HOST, API_PORT, UNIVERSE, RSI_PERIOD,
                    RSI_ENTRY_THRESHOLD, RSI_EXIT_THRESHOLD,
                    MAX_POSITIONS, MAX_DAYS_HELD, INITIAL_CAPITAL)
import db

logger = logging.getLogger(__name__)

app = Flask(__name__)
DASHBOARD_DIR = os.path.join(os.path.dirname(__file__), "dashboard")


# ─── DASHBOARD ────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(DASHBOARD_DIR, "index.html")


# ─── API ENDPOINTS ────────────────────────────────────────────────────────────

@app.route("/api/status")
def api_status():
    tws_connected = db.get_state("tws_connected", "false") == "true"
    tws_last = db.get_state("tws_last_connect", "—")
    open_trades = db.get_open_trades()
    capital = db.get_virtual_capital() or INITIAL_CAPITAL
    return jsonify({
        "system": "connors_live",
        "strategy": "RSI(2) Connors Mean Reversion",
        "tws_connected": tws_connected,
        "tws_last_connect": tws_last,
        "open_positions": len(open_trades),
        "max_positions": MAX_POSITIONS,
        "capital": round(capital, 2),
        "initial_capital": INITIAL_CAPITAL,
        "pnl_total": round(capital - INITIAL_CAPITAL, 2),
        "pnl_pct": round((capital / INITIAL_CAPITAL - 1) * 100, 2),
    })


@app.route("/api/config")
def api_config():
    return jsonify({
        "universe": UNIVERSE,
        "rsi_period": RSI_PERIOD,
        "rsi_entry": RSI_ENTRY_THRESHOLD,
        "rsi_exit": RSI_EXIT_THRESHOLD,
        "max_positions": MAX_POSITIONS,
        "max_days": MAX_DAYS_HELD,
        "initial_capital": INITIAL_CAPITAL,
    })


@app.route("/api/positions")
def api_positions():
    trades = db.get_open_trades()
    return jsonify({"positions": trades, "count": len(trades)})


@app.route("/api/trades")
def api_trades():
    n = request.args.get("n", 50, type=int)
    return jsonify(db.get_trade_history(n))


@app.route("/api/trades/stats")
def api_stats():
    return jsonify(db.get_stats())


@app.route("/api/signals")
def api_signals():
    n = request.args.get("n", 20, type=int)
    return jsonify(db.get_recent_signals(n))


@app.route("/api/events")
def api_events():
    n = request.args.get("n", 50, type=int)
    return jsonify(db.get_recent_events(n))


@app.route("/api/capital")
def api_capital():
    return jsonify({
        "current": db.get_virtual_capital(),
        "initial": INITIAL_CAPITAL,
        "history": db.get_capital_history(),
    })


# ─── ARRANQUE ─────────────────────────────────────────────────────────────────

def start_api():
    os.makedirs(DASHBOARD_DIR, exist_ok=True)
    app.run(host=API_HOST, port=API_PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    db.init_db()
    start_api()
