#!/usr/bin/env python3
"""
AutoInver — IBKR Bridge Server v3
- Conecta a IB Gateway (cuenta paper, puerto 4002)
- SQLite para persistencia de datos intraday y diarios
- Descarga automática diaria a las 16:35 ET de las 50 candidatas
- Endpoints REST para la app HTML
"""

import threading, time, datetime, queue, logging, sqlite3, os
try:
    import pytz
except ImportError:
    os.system('pip install pytz')
    import pytz
from flask import Flask, jsonify, request
from flask_cors import CORS

try:
    from ibapi.client import EClient
    from ibapi.wrapper import EWrapper
    from ibapi.contract import Contract
    from ibapi.common import BarData
    IB_AVAILABLE = True
except ImportError:
    IB_AVAILABLE = False
    print("IB API no instalada. Ejecuta: pip install ibapi")

app = Flask(__name__)
CORS(app)
logging.basicConfig(level=logging.WARNING)

# ── Configuración IB Gateway ─────────────────────────────────────
GATEWAY_PORT = 4002  # Paper trading
CLIENT_ID = 43

# ── Universe — 50 candidatas S&P 500 ─────────────────────────────
UNIVERSE = [
    'NVDA','AMD','META','TSLA','AMZN','GOOGL','MSFT','AAPL','CRM','ADBE',
    'NFLX','PYPL','XYZ','SHOP','UBER','PLTR','COIN','ROKU','SNAP','SOFI',
    'ARM','MU','SMCI','DKNG','RIVN','MSTR','HOOD','RBLX','LYFT','DASH',
    'ABNB','PINS','ZM','CRWD','NET','DDOG','SNOW','U','PATH','GTLB',
    'NU','CELH','WOLF','AFRM','CPNG','GRAB','BILL','IONQ','RXRX','ZS'
]

# Exchange overrides for ambiguous tickers
EXCH_MAP = {
    'XYZ':'NYSE','SHOP':'NYSE','UBER':'NYSE','CRM':'NYSE','SNAP':'NYSE',
    'COIN':'NASDAQ','PLTR':'NASDAQ','RIVN':'NASDAQ','SOFI':'NASDAQ',
    'ROKU':'NASDAQ','DKNG':'NASDAQ','ARM':'NASDAQ','SMCI':'NASDAQ',
    'LYFT':'NASDAQ','DASH':'NYSE','ABNB':'NASDAQ','PINS':'NYSE',
    'ZM':'NASDAQ','CRWD':'NASDAQ','NET':'NYSE','DDOG':'NASDAQ','SNOW':'NYSE',
    'GTLB':'NASDAQ','NU':'NYSE','CELH':'NASDAQ','AFRM':'NASDAQ',
    'CPNG':'NYSE','GRAB':'NASDAQ','BILL':'NYSE','IONQ':'NYSE',
}

# ── SQLite setup ──────────────────────────────────────────────────
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'autoinver_data.db')

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS daily (
            ticker TEXT NOT NULL,
            date   TEXT NOT NULL,
            open   REAL, high REAL, low REAL, close REAL, volume REAL,
            PRIMARY KEY (ticker, date)
        );
        CREATE TABLE IF NOT EXISTS intraday (
            ticker TEXT NOT NULL,
            date   TEXT NOT NULL,
            time   TEXT NOT NULL,
            open   REAL, high REAL, low REAL, close REAL,
            PRIMARY KEY (ticker, date, time)
        );
        CREATE INDEX IF NOT EXISTS idx_intraday_ticker_date ON intraday(ticker, date);
        CREATE INDEX IF NOT EXISTS idx_daily_ticker ON daily(ticker);
    """)
    # Migrate existing DB: add volume column if missing
    try:
        conn.execute("ALTER TABLE daily ADD COLUMN volume REAL")
        print("[DB] Columna volume añadida a daily")
    except Exception:
        pass  # already exists
    conn.commit()
    conn.close()
    print(f"DB iniciada: {DB_PATH}")

# ── IB Gateway Client ────────────────────────────────────────────
class IBApp(EWrapper, EClient):
    def __init__(self):
        EWrapper.__init__(self); EClient.__init__(self, wrapper=self)
        self._req_id  = 0
        self._pending = {}
        self._lock    = threading.Lock()
        self.connected = False

    def next_id(self):
        with self._lock:
            self._req_id += 1
            return self._req_id

    def nextValidId(self, orderId):
        self.connected = True

    def historicalData(self, reqId, bar: BarData):
        q = self._pending.get(reqId)
        if q: q.put({'date':bar.date,'open':bar.open,'high':bar.high,'low':bar.low,'close':bar.close,'volume':getattr(bar,'volume',0)})

    def historicalDataEnd(self, reqId, start, end):
        q = self._pending.get(reqId)
        if q: q.put(None)

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=None):
        if errorCode in (2104,2106,2158,2176): return
        print(f"[IB] Error {errorCode}: {errorString} (reqId={reqId})")
        q = self._pending.get(reqId)
        if q: q.put({'error': f"{errorCode}: {errorString}"})

    def get_bars(self, ticker, resolution, days):
        if not self.connected:
            raise RuntimeError("No conectado a IB Gateway")
        contract = Contract()
        contract.symbol   = ticker
        contract.secType  = "STK"
        contract.exchange = EXCH_MAP.get(ticker, "SMART")
        contract.currency = "USD"
        if ticker in EXCH_MAP and EXCH_MAP[ticker] != contract.exchange:
            contract.primaryExch = EXCH_MAP[ticker]
            contract.exchange = "SMART"

        bar_size = {'1min':'1 min','daily':'1 day'}.get(resolution,'1 day')

        if resolution == '1min':
            chunks, end_dt, remaining = [], datetime.datetime.now(), min(days, 180)
            while remaining > 0:
                fetch   = min(3, remaining)
                end_str = end_dt.strftime('%Y%m%d %H:%M:%S') + ' US/Eastern'
                chunk   = self._fetch(contract, end_str, f"{fetch} D", bar_size)
                if isinstance(chunk, dict) and 'error' in chunk: break
                chunks  = chunk + chunks
                end_dt -= datetime.timedelta(days=fetch)
                remaining -= fetch
            return chunks
        else:
            duration = f"{max(1,round(days/365))} Y" if days > 365 else f"{days} D"
            end_str  = datetime.datetime.now().strftime('%Y%m%d %H:%M:%S') + ' US/Eastern'
            result   = self._fetch(contract, end_str, duration, bar_size)
            if isinstance(result, dict) and 'error' in result:
                raise RuntimeError(result['error'])
            return result

    def _fetch(self, contract, end_str, duration, bar_size):
        req_id = self.next_id()
        q = queue.Queue()
        self._pending[req_id] = q
        self.reqHistoricalData(req_id, contract, end_str, duration, bar_size, "TRADES", 0, 1, False, [])
        bars, start = [], time.time()
        while True:
            if time.time() - start > 90:
                raise RuntimeError(f"Timeout {contract.symbol}")
            try:
                item = q.get(timeout=1)
            except queue.Empty:
                continue
            if item is None: break
            if isinstance(item, dict) and 'error' in item:
                del self._pending[req_id]; return item
            bars.append(item)
        del self._pending[req_id]
        return bars


ib = None

def get_ib():
    global ib
    if ib and ib.connected: return ib
    if not IB_AVAILABLE: return None
    ib = IBApp()
    try:
        ib.connect('127.0.0.1', GATEWAY_PORT, clientId=CLIENT_ID)
        threading.Thread(target=ib.run, daemon=True).start()
        for _ in range(50):
            if ib.connected: break
            time.sleep(0.1)
        if ib.connected:
            print(f"Conectado a IB Gateway paper (puerto {GATEWAY_PORT})")
            return ib
        ib.disconnect(); ib = None
    except Exception as e:
        print(f"Error conectando a IB Gateway puerto {GATEWAY_PORT}: {e}"); ib = None
    return None


ET = pytz.timezone('America/New_York')
UTC = pytz.utc

def normalize(bars):
    out = []
    for b in bars:
        try:
            d = str(b['date']).strip()
            parts = d.split()
            vol = b.get('volume', 0) or 0
            if len(parts) >= 2:
                dt_utc = pytz.utc.localize(datetime.datetime.strptime(parts[0]+' '+parts[1], '%Y%m%d %H:%M:%S'))
                dt_et  = dt_utc.astimezone(pytz.timezone('America/New_York'))
                out.append({'date':dt_et.strftime('%Y-%m-%d'),'time':dt_et.strftime('%H:%M'),
                            'open':b['open'],'high':b['high'],'low':b['low'],'close':b['close']})
            else:
                dt = datetime.datetime.strptime(parts[0], '%Y%m%d')
                out.append({'date':dt.strftime('%Y-%m-%d'),
                            'open':b['open'],'high':b['high'],'low':b['low'],'close':b['close'],'volume':vol})
        except Exception as e:
            print(f"[normalize error] {b}: {e}")
    return out


def save_daily(ticker, bars):
    conn = get_db()
    conn.executemany(
        "INSERT OR REPLACE INTO daily(ticker,date,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?)",
        [(ticker, b['date'], b['open'], b['high'], b['low'], b['close'], b.get('volume',0)) for b in bars]
    )
    conn.commit(); conn.close()

def save_intraday(ticker, bars):
    conn = get_db()
    conn.executemany(
        "INSERT OR REPLACE INTO intraday(ticker,date,time,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
        [(ticker, b['date'], b['time'], b['open'], b['high'], b['low'], b['close']) for b in bars]
    )
    conn.commit(); conn.close()

def get_last_daily_date(ticker):
    conn = get_db()
    row = conn.execute("SELECT MAX(date) as d FROM daily WHERE ticker=?", (ticker,)).fetchone()
    conn.close()
    return row['d'] if row else None

def get_last_intraday_date(ticker):
    conn = get_db()
    row = conn.execute("SELECT MAX(date) as d FROM intraday WHERE ticker=?", (ticker,)).fetchone()
    conn.close()
    return row['d'] if row else None

def get_intraday_days_count(ticker):
    conn = get_db()
    row = conn.execute("SELECT COUNT(DISTINCT date) as n FROM intraday WHERE ticker=?", (ticker,)).fetchone()
    conn.close()
    return row['n'] if row else 0


# ── Daily auto-download job ───────────────────────────────────────
_download_running = False

def daily_download_job():
    global _download_running
    if _download_running:
        print("[SCHEDULER] Ya hay una descarga en curso — abortando")
        return
    _download_running = True
    try:
        print(f"\n[SCHEDULER] Iniciando descarga — {datetime.datetime.now()}")
        c = get_ib()
        if not c:
            print("[SCHEDULER] No conectado a IB Gateway — abortando")
            return
        for ticker in UNIVERSE:
            try:
                current_days = get_intraday_days_count(ticker)
                intra_days = 30 if current_days < 23 else 2

                daily_raw  = c.get_bars(ticker, 'daily', 10)
                daily_norm = normalize(daily_raw)
                if daily_norm: save_daily(ticker, daily_norm)

                intra_raw  = c.get_bars(ticker, '1min', intra_days)
                intra_norm = normalize(intra_raw)
                if intra_norm: save_intraday(ticker, intra_norm)

                days = get_intraday_days_count(ticker)
                print(f"[SCHEDULER] {ticker}: {len(intra_norm)} 1min bars ({days} días acumulados)")
                time.sleep(1)
            except Exception as e:
                print(f"[SCHEDULER] Error {ticker}: {e}")
        print("[SCHEDULER] Completado")
    finally:
        _download_running = False

def run_scheduler():
    """Dispara la descarga siempre a las 16:35 ET, independientemente del horario local."""
    ET = pytz.timezone('America/New_York')
    TRIGGER_HOUR, TRIGGER_MIN = 16, 35
    print(f"[SCHEDULER] Programado para {TRIGGER_HOUR}:{TRIGGER_MIN:02d} ET cada día hábil")
    last_run_date = None
    while True:
        now_et = datetime.datetime.now(ET)
        today  = now_et.date()
        if now_et.weekday() < 5:
            if (now_et.hour == TRIGGER_HOUR and now_et.minute == TRIGGER_MIN
                    and last_run_date != today):
                last_run_date = today
                daily_download_job()
        time.sleep(30)


# ── Routes ────────────────────────────────────────────────────────
@app.route('/status')
def status():
    c = get_ib()
    if c and c.connected: return jsonify({'ok':True,'msg':'Conectado a IB Gateway paper'})
    return jsonify({'ok':False,'msg':'No conectado a IB Gateway'}), 503

@app.route('/ticker')
def ticker_endpoint():
    t   = request.args.get('ticker','').upper().strip()
    dd  = int(request.args.get('daily_days', 400))
    ind = int(request.args.get('intraday_days', 30))
    if not t: return jsonify({'error':'Falta ticker'}), 400
    c = get_ib()
    if not c: return jsonify({'error':'No conectado a IB Gateway'}), 503
    try:
        daily_raw    = c.get_bars(t, 'daily', dd)
        intraday_raw = c.get_bars(t, '1min', ind) if ind > 0 else []
        daily_norm   = normalize(daily_raw)
        intra_norm   = normalize(intraday_raw)

        if daily_norm:   save_daily(t, daily_norm)
        if intra_norm:   save_intraday(t, intra_norm)

        intra_by_date = {}
        for b in intra_norm:
            intra_by_date.setdefault(b['date'],[]).append(b)
        return jsonify({'ok':True,'ticker':t,'daily':daily_norm,'intraday':intra_by_date})
    except Exception as e:
        return jsonify({'error':str(e)}), 500

@app.route('/db/intraday')
def db_intraday():
    """Serve intraday from SQLite — up to 180 days."""
    t    = request.args.get('ticker','').upper().strip()
    days = int(request.args.get('days', 30))
    if not t: return jsonify({'error':'Falta ticker'}), 400
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    conn = get_db()
    rows = conn.execute(
        "SELECT date,time,open,high,low,close FROM intraday WHERE ticker=? AND date>=? ORDER BY date,time",
        (t, cutoff)
    ).fetchall()
    conn.close()
    by_date = {}
    for r in rows:
        by_date.setdefault(r['date'],[]).append({
            'time':r['time'],'open':r['open'],'high':r['high'],'low':r['low'],'close':r['close']
        })
    return jsonify({'ok':True,'ticker':t,'days':len(by_date),'intraday':by_date})

@app.route('/db/daily')
def db_daily():
    """Serve daily bars from SQLite."""
    t    = request.args.get('ticker','').upper().strip()
    days = int(request.args.get('days', 400))
    if not t: return jsonify({'error':'Falta ticker'}), 400
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    conn = get_db()
    rows = conn.execute(
        "SELECT date,open,high,low,close,volume FROM daily WHERE ticker=? AND date>=? ORDER BY date",
        (t, cutoff)
    ).fetchall()
    conn.close()
    return jsonify({'ok':True,'ticker':t,
                    'daily':[dict(r) for r in rows]})

@app.route('/db/status')
def db_status():
    """Returns accumulated intraday days per ticker."""
    conn = get_db()
    rows = conn.execute(
        "SELECT ticker, COUNT(DISTINCT date) as days, MAX(date) as last_date FROM intraday GROUP BY ticker ORDER BY ticker"
    ).fetchall()
    conn.close()
    return jsonify({'ok':True,'tickers':[dict(r) for r in rows]})

@app.route('/db/reset_intraday')
def db_reset_intraday():
    """Borra todo el intraday y relanza descarga completa."""
    conn = get_db()
    conn.execute("DELETE FROM intraday")
    conn.commit()
    conn.close()
    print("[RESET] Intraday borrado — relanzando descarga completa")
    threading.Thread(target=daily_download_job, daemon=True).start()
    return jsonify({'ok': True, 'msg': 'Intraday borrado. Descarga completa iniciada en background.'})

@app.route('/db/download_now')
def db_download_now():
    """Trigger manual download for all universe tickers."""
    threading.Thread(target=daily_download_job, daemon=True).start()
    return jsonify({'ok':True,'msg':'Descarga iniciada en background'})


if __name__ == '__main__':
    init_db()

    threading.Thread(target=run_scheduler, daemon=True).start()

    print("=" * 55)
    print("  AutoInver — IBKR Server v3")
    print("  IB Gateway paper · puerto 4002")
    print("=" * 55)
    print(f"  DB: {DB_PATH}")
    print("  Descarga automática: 16:35 ET cada día")
    print("  http://localhost:5001")
    print()
    print("  Endpoints:")
    print("  GET /status")
    print("  GET /ticker?ticker=X&daily_days=400&intraday_days=30")
    print("  GET /db/intraday?ticker=X&days=180")
    print("  GET /db/daily?ticker=X&days=400")
    print("  GET /db/status")
    print("  GET /db/download_now  (descarga manual)")
    print("=" * 55)
    app.run(host='127.0.0.1', port=5001, debug=False)
