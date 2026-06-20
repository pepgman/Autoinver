# AutoInver Live v1.4 — Cómo funciona cada módulo

## Visión general

AutoInver Live es un bot de trading de reversión a la media. Cada día de mercado calcula un **score compuesto** para 7 acciones, compra al cierre la de mayor score (la más sobrevendida con mayor caída y volumen), y la vende al día siguiente cuando toca el Take Profit o el Stop Loss.

El algoritmo v1.4 selecciona el ticker a comprar con la fórmula:

```
Score_entrada = RSI10_norm × (1 + Dist_MA20) × Vol_rel
```

Todo el flujo es automático y cronométrico. Usa la API de Interactive Brokers (IB Gateway) para datos y órdenes, SQLite para persistencia y Flask para el dashboard web.

---

## Estructura de archivos

```
autoinver_live/
├── main.py           → Punto de entrada. Arranca todo.
├── config.py         → Todos los parámetros del sistema.
├── db.py             → Base de datos SQLite.
├── scheduler.py      → Los 5 jobs cronométricos de trading.
├── api_server.py     → Servidor REST para el dashboard.
├── modules/
│   ├── connection.py → Conexión a IB Gateway + reconexión automática.
│   ├── signal.py     → Score compuesto v1.4 + RSI Wilder + selección.
│   ├── filters.py    → Filtros de mercado (SPY MA200, earnings, volumen...).
│   ├── execution.py  → Construcción y envío de órdenes a IBKR.
│   └── risk.py       → Control de riesgo y límites de pérdida.
└── dashboard/
    └── index.html    → Interfaz web.
```

---

## main.py — El arranque

**Qué hace:** Es el punto de entrada. Arranca el sistema completo.

**Flujo:**
1. Configura el logging (consola + archivo `autoinver.log`).
2. Inicializa la base de datos SQLite.
3. Arranca el scheduler (los jobs de trading) en el hilo principal.
4. Arranca el servidor Flask en un hilo aparte (daemon).
5. Se queda en un bucle infinito con health checks hasta que recibe Ctrl+C.
6. Al recibir Ctrl+C, desconecta de TWS limpiamente.

**Parámetros que usa de config.py:** `PAPER_MODE`, `LOG_PATH`, `LOG_LEVEL`, `API_HOST`, `API_PORT`.

---

## config.py — La configuración central

**Qué hace:** Almacena todos los parámetros del sistema en un solo lugar. Ningún módulo tiene "números mágicos" propios: todo viene de aquí.

**Parámetros más importantes:**

| Parámetro | Valor por defecto | Para qué sirve |
|---|---|---|
| `PAPER_MODE` | `True` | Modo paper (puerto 4002) vs real (puerto 7496) |
| `TWS_PORT` | `4002` | Puerto de IB Gateway en paper |
| `UNIVERSE` | 7 tickers | Acciones que analiza cada día (se cambian según backtest) |
| `RSI_PERIOD` | `10` | Período del RSI Wilder |
| `RSI_LOOKBACK` | `400` | Días de historia descargados |
| `TAKE_PROFIT_PCT` | `1.8` | % de ganancia para cerrar en TP (se cambia según backtest) |
| `STOP_LOSS_PCT` | `0.1` | % de pérdida para cerrar en SL (se cambia según backtest) |
| `FIXED_CAPITAL` | `10_000` | USD fijos por operación (0 = usar `CAPITAL_PCT`) |
| `SIGNAL_TIME_ET` | `"15:50"` | Hora de calcular el score |
| `ORDER_TIME_ET` | `"15:55"` | Hora de enviar la orden MOC |
| `CHECK_FILL_ET` | `"16:05"` | Hora de verificar si la MOC se ejecutó |
| `EOD_CLOSE_ET` | `"16:10"` | Hora de cierre forzado (día siguiente) |
| `MAX_DAILY_LOSS_PCT` | `3.0` | Pérdida máxima diaria antes de parar |
| `MAX_WEEKLY_LOSS_PCT` | `6.0` | Pérdida máxima semanal antes de parar |
| `FILTER_SPY_MA200` | `True` | Activar filtro SPY > MA200 |

**Nota:** `UNIVERSE` y `TAKE_PROFIT_PCT`/`STOP_LOSS_PCT` se actualizan manualmente según los resultados del backtest. El grupo actual validado es CRWD, AMD, LYFT, NU, CELH, IONQ, ZM con TP=4.6% y SL=0.1%.

---

## db.py — La base de datos

**Qué hace:** Gestiona una base de datos SQLite con 5 tablas. Todos los módulos leen y escriben a través de este módulo.

**Las 5 tablas:**

| Tabla | Qué almacena |
|---|---|
| `signals` | La señal calculada cada día: ticker elegido, RSI, ranking JSON con score completo, si pasó filtros |
| `orders` | Las órdenes enviadas a IBKR: IDs, tipo, estado (PENDING/FILLED/CANCELLED...) |
| `trades` | El historial de operaciones: entrada, salida, P&L, tipo de cierre (TP/SL/EOD) |
| `system_state` | Estado actual del sistema en pares clave-valor (ticker de hoy, IDs de órdenes, si está en halt...) |
| `event_log` | Registro de eventos importantes para auditoría |

**Funciones principales:**
- `init_db()` — Crea las tablas si no existen.
- `set_state(key, value)` / `get_state(key)` — Lee/escribe el estado actual del sistema.
- `save_signal(data)` — Guarda la señal del día. El campo `rsi_ranking` es un JSON que incluye score, RSI, dist_ma20 y vol_rel de cada ticker.
- `save_order(data)` / `update_order_status(...)` — Gestiona órdenes.
- `open_trade(data)` / `close_trade(trade_id, exit_price, exit_type)` — Abre y cierra operaciones.
- `get_stats()` — Devuelve estadísticas: win rate, P&L total, etc.
- `log_event(level, event, details)` — Guarda un evento.

**Thread-safety:** Usa modo WAL de SQLite para permitir lecturas y escrituras concurrentes sin bloqueos.

---

## scheduler.py — El corazón del sistema

**Qué hace:** Define y ejecuta los 5 jobs cronométricos que forman el ciclo de trading diario. Usa APScheduler con timezone `US/Eastern`.

**Los 5 jobs:**

### 1. `job_calculate_signal()` — 15:50 ET
- Descarga 400 días de datos OHLCV para cada ticker del universo.
- Calcula el **score compuesto v1.4** de cada uno:
  - RSI10_norm = (100 - RSI(10)) / 100
  - Dist_MA20 = (MA20 - close) / MA20
  - Vol_rel = volume_hoy / volume_MA20
  - Score = RSI10_norm × (1 + Dist_MA20) × Vol_rel
- Ordena por score descendente y elige el de mayor score.
- Ejecuta todos los filtros de mercado.
- Guarda el resultado en la tabla `signals`.

### 2. `job_place_order()` — 15:55 ET
- Lee la señal guardada a las 15:50.
- Si los filtros pasaron, calcula el número de acciones a comprar.
- Envía el bracket MOC a IBKR (3 órdenes: compra MOC + TP + SL).
- Guarda los IDs de órdenes en la BD.

### 3. `job_check_fill()` — 16:05 ET
- Verifica si la orden MOC se ejecutó en el cierre.
- Si SÍ: abre el trade en BD con el precio de ejecución real.
- Si NO: cancela el bracket.

### 4. `job_morning_check()` — 09:35 ET (día siguiente)
- Verifica el estado del bracket abierto.
- Log informativo para saber si TP o SL ya se ejecutaron.

### 5. `job_eod_close()` — 16:10 ET (día siguiente)
- Si la posición sigue abierta (ni TP ni SL se ejecutaron): lanza orden MKT SELL de emergencia.
- Cierra el trade en BD con tipo `EOD`.

---

## modules/connection.py — La conexión con IBKR

**Qué hace:** Gestiona la conexión con IB Gateway usando la API oficial de Interactive Brokers.

**Clase `IBKRApp`:**
- Hereda de `EWrapper` + `EClient` (la API oficial de IBKR).
- Implementa todos los callbacks necesarios: confirmación de conexión, estado de órdenes, ejecuciones, datos históricos (OHLCV con volumen), saldo de cuenta y posiciones abiertas.
- Thread-safe para obtener el siguiente `orderId`.

**Clase `ConnectionManager`:**
- Singleton que gestiona el ciclo de vida de la conexión.
- Si se desconecta, reconecta automáticamente con backoff exponencial (empieza en 5s, sube hasta 120s, máximo 20 reintentos).
- Expone `conn_manager` como instancia global accesible desde cualquier módulo.

**Función `make_stock_contract(ticker)`:**
- Crea el objeto `Contract` de IBKR para una acción (exchange SMART, exchange primario según ticker).

**Método clave `get_historical_data(ticker, duration, bar_size)`:**
- Descarga datos históricos OHLCV de forma síncrona (bloquea hasta recibir todos los datos o timeout de 30s).
- Cada barra incluye: date, open, high, low, close, volume.

---

## modules/signal.py — El score compuesto y la selección

**Qué hace:** Calcula el score compuesto v1.4 para cada ticker y elige el de mayor score.

### Funciones de datos

**`fetch_closes(ticker, lookback)`:**
- Descarga precios de cierre diarios de IBKR.
- Usado por `filters.py` para el filtro SPY MA200.

**`fetch_daily_bars(ticker, lookback)`:**
- Descarga barras OHLCV completas (open, high, low, close, volume).
- Usado internamente para calcular el score compuesto.

### Funciones de cálculo

**`calc_rsi_wilder(closes, period=10)`:**
- Implementa el RSI de Wilder exacto (distinto del RSI estándar de EMA).
- Inicializa con la media simple de los primeros `period` periodos.
- Luego aplica suavizado exponencial con `alpha = 1/period`.

**`calc_composite_score(bars, period=10)`:**
- Calcula los 3 componentes del score v1.4:
  - **RSI10_norm** = `(100 - RSI(10)) / 100` — más alto = más sobrevendido
  - **Dist_MA20** = `(MA20 - close) / MA20` — positivo = precio debajo de su media 20d
  - **Vol_rel** = `volume_hoy / volume_MA20` — más alto = más volumen que lo habitual. Si no hay datos de volumen: Vol_rel = 1 (neutral)
- Score = RSI10_norm × (1 + Dist_MA20) × Vol_rel
- Requiere al menos 21 barras.

**`compute_rsi_ranking()`:**
- Descarga barras OHLCV de los 7 tickers del universo.
- Calcula el score compuesto para cada uno.
- Ordena por score DESCENDENTE (el de mayor score = mejor candidato).
- Calcula precios de TP y SL sobre el precio actual.
- Devuelve el ranking completo (con score, RSI, dist_ma20, vol_rel de cada ticker), el ticker seleccionado y sus precios objetivo.

**`compute_and_save_signal(...)`:**
- Llama a `compute_rsi_ranking()` y guarda el resultado en la BD.
- Es la función que llama el scheduler a las 15:50.

---

## modules/filters.py — Los filtros de mercado

**Qué hace:** Aplica 5 filtros antes de operar. Si alguno falla, no se envía orden. Cada filtro se puede activar/desactivar en `config.py`.

**Los 5 filtros:**

| Filtro | Activo por defecto | Qué comprueba |
|---|---|---|
| `filter_spy_ma200()` | Sí | SPY cotiza por encima de su media de 200 días |
| `filter_no_open_position()` | Siempre | No hay ya una posición abierta (solo 1 simultánea) |
| `filter_earnings(ticker)` | Sí | El ticker no tiene earnings hoy ni mañana |
| `filter_volume(ticker)` | Sí | Volumen medio 20 días >= 1.000.000 |
| `filter_min_capital()` | Siempre | Capital en cuenta >= `MIN_TRADE_CAPITAL` ($1.000) |

**`run_all_filters(ticker)`:**
- Ejecuta los 5 filtros en orden.
- Para en el primero que falle (short-circuit).
- Devuelve: `(filter_passed, razon_del_fallo, spy_above_ma200)`.

---

## modules/execution.py — Las órdenes

**Qué hace:** Construye y envía órdenes a IBKR. Gestiona el bracket de 3 órdenes.

**El bracket MOC:**
Un bracket es un conjunto de 3 órdenes ligadas:
1. **Parent MOC** — Compra al precio de cierre del mercado.
2. **TP (Limit Order, GTC)** — Vende si sube al precio objetivo.
3. **SL (Stop Order, GTC)** — Vende si baja al precio de stop.

Las órdenes TP y SL están en un grupo OCA (One Cancels All): si una se ejecuta, la otra se cancela automáticamente. El bracket persiste en IBKR aunque el script caiga.

**Funciones principales:**
- `place_bracket_moc(ticker, shares, tp_price, sl_price)` — Envía el bracket completo y guarda IDs en BD.
- `calc_shares(capital, price)` — Calcula acciones a comprar. Si `FIXED_CAPITAL > 0`, usa capital fijo; si no, usa el porcentaje `CAPITAL_PCT`.
- `check_parent_fill(parent_id)` — Espera y comprueba si la MOC se ejecutó.
- `cancel_bracket(parent_id, tp_id, sl_id)` — Cancela las 3 órdenes.
- `close_position_market(ticker, shares)` — Orden MKT de emergencia para cerrar.
- `reconcile_on_startup()` — Al arrancar, compara el estado de BD con IBKR para detectar inconsistencias.

---

## modules/risk.py — El control de riesgo

**Qué hace:** Monitorea las pérdidas y detiene el bot automáticamente si se superan los límites.

**Métricas calculadas:**
- **P&L diario %** — Suma de ganancias/pérdidas de los trades cerrados hoy.
- **P&L semanal %** — Ídem pero desde el lunes de la semana actual.
- **Pérdidas consecutivas** — Cuántas pérdidas seguidas hay en el historial reciente.

**Reglas de halt (parada automática):**
| Condición | Acción |
|---|---|
| P&L diario <= -3% | HALT: detiene nuevas órdenes |
| P&L semanal <= -6% | HALT: detiene nuevas órdenes |
| 5 pérdidas consecutivas | Alerta (no detiene, solo avisa) |

**El halt es persistente:** Se guarda en la BD (`system_state`). Si el bot se reinicia, sigue en halt. Solo el usuario puede resetearlo manualmente desde el dashboard (`POST /api/risk/reset`).

**`get_risk_status()`:** Devuelve el estado completo de riesgo para el dashboard.

---

## api_server.py — El dashboard REST

**Qué hace:** Servidor Flask que expone la información del sistema a la interfaz web en `http://localhost:5000`.

**Endpoints principales:**

| Endpoint | Método | Qué devuelve |
|---|---|---|
| `/api/status` | GET | Estado general: conexión TWS, cuenta, posiciones |
| `/api/signal` | GET | Señal del día: ticker elegido, score, RSI, ranking completo |
| `/api/signals/recent` | GET | Últimas N señales |
| `/api/position` | GET | Posición abierta con P&L no realizado |
| `/api/trades` | GET | Historial de trades cerrados |
| `/api/trades/stats` | GET | Estadísticas: win rate, P&L total, mejor/peor trade |
| `/api/orders` | GET | Órdenes del día |
| `/api/risk` | GET | Estado del riesgo: halt, pérdidas del día/semana |
| `/api/risk/reset` | POST | Resetea el halt manual |
| `/api/events` | GET | Log de eventos recientes |
| `/api/config` | GET | Configuración actual del sistema |
| `/api/manual/close` | POST | Cierre manual de la posición abierta |
| `/api/manual/signal` | POST | Recalcula la señal manualmente |

---

## Flujo completo de un día de trading

```
Día D:
  15:50 ET → Descarga OHLCV de 7 tickers + SPY
           → Calcula score compuesto v1.4 de cada ticker
           → Elige el de mayor score
           → Aplica filtros (SPY MA200, posición, earnings, volumen, capital)

  15:55 ET → Si filtros OK: envía bracket MOC
           → 3 órdenes: BUY MOC (parent) + SELL LMT (TP) + SELL STP (SL)
           → Grupo OCA: si TP ejecuta → SL se cancela, y viceversa

  16:00 ET → Mercado cierra, la MOC se ejecuta al precio oficial de cierre

  16:05 ET → Confirma ejecución de la MOC
           → Abre trade en BD con precio real de ejecución
           → Recalcula TP/SL sobre precio real

Día D+1:
  09:35 ET → Morning check: ¿el bracket sigue activo?

  Durante el día → IBKR gestiona el bracket automáticamente
                 → Si precio sube hasta TP → venta automática → SL cancelado
                 → Si precio baja hasta SL → venta automática → TP cancelado

  16:10 ET → Si aún hay posición abierta: cierre forzado por orden de mercado
           → Trade cerrado con tipo "EOD"
```

---

## Resumen de interacciones entre módulos

```
main.py
  ├── scheduler.py (5 jobs de trading en US/Eastern)
  │     ├── signal.py      → score compuesto v1.4 (RSI + Dist_MA20 + Vol_rel)
  │     │     └── connection.py → descarga barras OHLCV de IBKR
  │     ├── filters.py     → filtros de mercado (SPY, earnings, volumen, capital)
  │     │     └── connection.py → precio SPY, volumen, saldo de cuenta
  │     ├── execution.py   → envía bracket MOC + TP + SL a IBKR
  │     │     └── connection.py → placeOrder, cancelOrder
  │     └── risk.py        → verifica límites de pérdida diaria/semanal
  │           └── db.py    → lee historial de trades
  ├── api_server.py (dashboard Flask en :5000)
  │     └── db.py, connection.py, risk.py, execution.py
  └── db.py (SQLite WAL — persistencia compartida por todos)
```

Todos los parámetros del sistema (universo, TP%, SL%, horarios, filtros, límites de riesgo) se ajustan editando únicamente `config.py`.
