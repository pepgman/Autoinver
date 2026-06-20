# Connors Live — Documentación del proyecto

## Qué es

Motor de ejecución en paper trading para la estrategia **AutoInver v3** (RSI(2) Connors mean-reversion sobre 22 ETFs). Convive en paralelo con **autoinver_live v1.4** (RSI(10) con acciones) en el mismo servidor Ubuntu y la misma cuenta paper IBKR.

Backtest validado: **+133.8% en 5 años (18.5% CAGR)** vs SPY buy & hold +61.6%.

---

## Infraestructura

| Recurso | autoinver_live v1.4 | Connors Live |
|---|---|---|
| Directorio | `/home/pep/Autoinver/autoinver_live/` | `/home/pep/Autoinver/connors_live/` |
| Servicio systemd | `autoinver_live` | `connors_live` |
| ClientId IBKR | 42 | 44 |
| Puerto API | 5000 | 5004 |
| Base de datos | `autoinver.db` | `connors_live.db` |
| Log | `autoinver.log` | `connors_live.log` |
| IB Gateway | Puerto 4002 (compartido) | Puerto 4002 (compartido) |
| Cuenta paper | DUP444808 (compartida) | DUP444808 (compartida) |

---

## Algoritmo

| Parámetro | Valor |
|---|---|
| Universo | 22 ETFs fijos (SPY, QQQ, DIA, IWM, MDY, RSP, XLF, XLK, XLE, XLV, XLI, XLU, XLP, XLY, XLB, SMH, XBI, KRE, XRT, XHB, IYR, VNQ) |
| Indicador | RSI Wilder período 2 |
| Entrada | RSI(2) < 10, orden MOC BUY |
| Salida | RSI(2) > 70 → MOC SELL, o días en posición ≥ 10 → MOC SELL |
| Max posiciones | 2 simultáneas |
| Asignación capital | Siempre capital/2 por slot (reservar para max_pos=2) |
| Filtros | Ninguno (MA200 OFF, VIX OFF, IBS OFF) |
| Stop loss | No hay (MAX_DAYS=10 actúa como stop temporal) |
| Take profit | No hay (sale por RSI > 70) |
| Capital inicial | $10,000 con compounding |

---

## Diferencias clave con v1.4

### Estrategia

| Aspecto | v1.4 (autoinver_live) | Connors Live |
|---|---|---|
| Estrategia | RSI(10) score compuesto: `RSI10_norm × (1 + Dist_MA20) × Vol_rel` | RSI(2) Wilder < 10 (sin score compuesto) |
| Universo | 7 acciones S&P500 de alta beta (AMD, LYFT, CELH, IONQ, ZM, CRWD, NU) | 22 ETFs fijos |
| Entrada | MOC BUY del ticker con mayor score | MOC BUY de los ETFs con RSI(2) < 10, priorizando RSI más bajo |
| Salida | Bracket OCA automático (LMT TP + STP SL) al día siguiente | MOC SELL diaria por RSI(2) > 70 o MAX_DAYS ≥ 10 |
| Max posiciones | 1 | 2 |
| Stop loss | SL fijo en bracket (0.1%) | No hay |
| Take profit | TP fijo en bracket (4.6%) | No hay (sale solo por RSI o tiempo) |
| Gestión D+1 | Bracket se gestiona solo en IBKR | Requiere evaluación diaria activa a las 15:45 ET |
| Filtros | SPY MA200, earnings, volumen, capital mínimo, posición abierta | Ninguno |
| Risk management | Límites diarios (-3%), semanales (-6%), consecutivas (5) | No implementado (la estrategia de ETFs tiene drawdown controlado) |

### Implicación arquitectónica más importante

**v1.4 usa bracket orders**: tras la MOC de entrada, IBKR gestiona automáticamente el cierre con TP/SL. El sistema no necesita hacer nada al día siguiente excepto verificar estado.

**Connors Live NO usa brackets**: cada día a las 15:45 ET debe activamente evaluar cada posición abierta (calcular RSI(2), contar días) y enviar MOC SELL si procede. Esto cambia fundamentalmente el scheduler — de 5 jobs (v1.4) a un flujo más simple pero con evaluación diaria obligatoria.

### Datos de precios

| Aspecto | v1.4 | Connors Live |
|---|---|---|
| Fuente | IBKR historical data (reqHistoricalData) | Polygon.io API |
| Lookback | 400 días (RSI(10) necesita más historia) | 15 días (RSI(2) estabiliza rápido) |
| Volumen | Usado en score compuesto (Vol_rel) | No usado |
| MA20 | Usado en score compuesto (Dist_MA20) | No usado |

---

## Diferencias en la base de datos (db.py)

### Tablas

| Tabla | v1.4 | Connors Live | Razón del cambio |
|---|---|---|---|
| `trades` | Sin `allocated`, sin `days_held` | Tiene `allocated` y `days_held` | `allocated` necesario para tracking de slots (capital/2); `days_held` necesario para MAX_DAYS exit |
| `signals` | Columnas de v1.4: `spy_above_ma200`, `tp_price`, `sl_price`, `filter_passed`, `UNIQUE(date)` | Simplificado: `candidates` JSON, `selected`, `action`, `details` | No hay filtros, no hay TP/SL, puede haber múltiples señales por día (entry + exit) |
| `orders` | Existe con `ibkr_tp_id`, `ibkr_sl_id` para bracket OCA | **No existe** | Connors no usa brackets — las órdenes son MOC simples, se trackean en `trades` |
| `capital` | No existe (solo `system_state.virtual_capital`) | **Tabla dedicada** con historial de cambios | Permite ver equity curve y auditar cada cambio de capital |
| `system_state` | Igual | Igual | Clave-valor para estado persistente |
| `event_log` | Igual | Igual | Log de eventos del sistema |

### Funciones CRUD

| Función | v1.4 | Connors Live | Razón |
|---|---|---|---|
| `get_open_trade()` | Retorna **1** trade (LIMIT 1) | **No existe** | v1.4 solo tiene 1 posición |
| `get_open_trades()` | **No existe** | Retorna **lista** de trades abiertos | Connors tiene hasta 2 posiciones simultáneas |
| `get_open_trade_by_ticker()` | **No existe** | Busca trade abierto de un ticker específico | Necesario para evaluar salida por ticker |
| `close_trade()` | `date_exit = date('now')` fijo | Acepta `exit_date` como parámetro, calcula `days_held` | Necesario para MAX_DAYS y para reconciliación con fechas pasadas |
| `save_signal()` | `ON CONFLICT(date) DO UPDATE` (1 señal/día) | `INSERT` simple (múltiples por día) | Puede haber señales de EXIT y ENTRY el mismo día |
| `save_order()` | Guarda bracket completo (parent + TP + SL) | **No existe** | No hay brackets |
| `update_order_status()` | Actualiza status de órdenes bracket | **No existe** | No hay órdenes bracket |
| `get_capital_history()` | **No existe** | Retorna historial completo de capital | Para equity curve en dashboard |

---

## Flujo diario

```
15:40 ET → Descargar precios de cierre parciales (Polygon.io, 22 ETFs)
15:45 ET → SALIDAS: Para cada posición abierta:
             - Calcular RSI(2) actual
             - Si RSI(2) > 70 → MOC SELL
             - Si días_en_posición ≥ 10 → MOC SELL
15:50 ET → ENTRADAS: Si hay slots libres (< 2 posiciones):
             - Calcular RSI(2) de los 22 ETFs
             - Filtrar RSI(2) < 10 → candidatos
             - Ordenar por RSI más bajo
             - Asignar capital/2 por slot libre
             - MOC BUY
16:00 ET → Mercado cierra, MOCs se ejecutan
16:05 ET → Verificar fills, actualizar BD
```

---

## Orden de implementación

| Paso | Módulo | Estado |
|---|---|---|
| 1 | `config.py` + `db.py` | ✅ Completado y verificado |
| 2 | `modules/data.py` (Polygon.io) | ⬜ Pendiente |
| 3 | `modules/signal.py` (RSI(2) + señales) | ⬜ Pendiente |
| 4 | `modules/connection.py` + `modules/execution.py` (IBKR) | ⬜ Pendiente |
| 5 | `scheduler.py` + `main.py` | ⬜ Pendiente |
| 6 | `api_server.py` + dashboard | ⬜ Pendiente |

---

## Tests de validación (pre-producción)

1. RSI(2) calculado coincide con backtest v3 para las mismas fechas
2. Órdenes MOC se envían y ejecutan correctamente en paper
3. No interfiere con v1.4 (clientIds separados, DBs separadas)
4. Scheduler dispara a las horas correctas ET
5. Ciclo completo: señal → orden → fill → registro en BD
