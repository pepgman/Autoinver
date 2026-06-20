# AutoInver v1.4 — Especificación del Algoritmo para Implementación Live

## Resumen
Sistema de trading algorítmico de reversión a la media. Opera una vez al día, una sola posición. Compra al cierre, vende al día siguiente.

---

## 1. Universo de candidatas (50 tickers)

```
NVDA, AMD, META, TSLA, AMZN, GOOGL, MSFT, AAPL, CRM, ADBE,
NFLX, PYPL, XYZ, SHOP, UBER, PLTR, COIN, ROKU, SNAP, SOFI,
ARM, MU, SMCI, DKNG, RIVN, MSTR, HOOD, RBLX, LYFT, DASH,
ABNB, PINS, ZM, CRWD, NET, DDOG, SNOW, U, PATH, GTLB,
NU, CELH, WOLF, AFRM, CPNG, GRAB, BILL, IONQ, RXRX, ZS
```

## 2. Selección del grupo de 7 tickers (score dinámico)

Se calcula un score para cada candidata y se eligen las 7 mejores. Este score se recalcula periódicamente (botón RECALCULAR GRUPO), no cada día.

```
Score_grupo = MRR × Beta × RSI_vol × ATR_norm × (1 - Corr_media × 0.5)
```

**Componentes:**

- **MRR** (Mean Reversion Rate): de todos los días donde RSI(10) < 35, ¿qué % de veces el precio subió al día siguiente? Si menos de 5 casos, MRR = 0.5
- **Beta**: covarianza(ticker, SPY) / varianza(SPY) sobre últimos 60 días de retornos diarios. Capped a min 0.5, max 3.0
- **RSI_vol**: desviación estándar del RSI(10) histórico, dividida entre 20, capped a max 2.0
- **ATR_norm**: ATR(14) / precio del último cierre, dividido entre 0.02, capped a max 2.0
- **Corr_media**: media de la correlación absoluta de retornos con las otras 19 top candidatas (últimos 60 días). Factor = (1 - Corr_media × 0.5)

Se rankean las 50, se toman las top 20 para calcular correlaciones, y se seleccionan las top 7.

**Grupo actual validado:** CRWD, AMD, LYFT, NU, CELH, IONQ, ZM

## 3. Señal diaria — Score compuesto de entrada (v1.4)

Cada día al cierre, para cada uno de los 7 tickers del grupo, se calcula:

```
Score_entrada = RSI10_norm × (1 + Dist_MA20) × Vol_rel
```

Se compra el ticker con el score más alto.

**Componentes:**

- **RSI10_norm**: `(100 - RSI(10)) / 100` — RSI(10) Wilder. Más alto = más sobrevendido
- **Dist_MA20**: `(MA20 - close) / MA20` — MA20 = media aritmética del precio de cierre de los últimos 20 días. Positivo = precio por debajo de su media
- **Vol_rel**: `volume_hoy / volume_MA20` — volume_MA20 = media del volumen de los últimos 20 días. Más alto = más volumen que lo habitual. Si no hay datos de volumen: Vol_rel = 1

## 4. RSI(10) Wilder — cálculo exacto

```
Período = 10
Para i = 1 a 10:
    d = close[i] - close[i-1]
    avgGain += max(d, 0)
    avgLoss += max(-d, 0)
avgGain /= 10
avgLoss /= 10
RSI[10] = 100 - (100 / (1 + avgGain/avgLoss))

Para i > 10:
    d = close[i] - close[i-1]
    avgGain = (avgGain × 9 + max(d, 0)) / 10
    avgLoss = (avgLoss × 9 + max(-d, 0)) / 10
    RSI[i] = avgLoss == 0 ? 100 : 100 - (100 / (1 + avgGain/avgLoss))
```

## 5. Filtro SPY MA200 (v1.1)

Antes de abrir posición, verificar:

```
Si SPY_close < MA200_SPY → NO OPERAR ese día
```

MA200_SPY = media aritmética de los últimos 200 cierres de SPY.

Si no hay datos suficientes de SPY → el filtro se desactiva (se permite operar).

## 6. Ejecución de la operación

### Entrada (día D al cierre)
- Compra al cierre del mercado (16:00 ET) el ticker con score más alto
- 100% del capital disponible en una sola posición

### Salida (día D+1)
- **TP** (Take Profit): orden límite de venta a `precio_compra × (1 + TP%)`
- **SL** (Stop Loss): orden stop de venta a `precio_compra × (1 - SL%)`
- Si el precio toca TP → venta al precio del TP
- Si el precio toca SL → venta al precio del SL
- Si toca ambos en la misma barra: el open de esa barra decide cuál fue primero
  - Si open ≥ precio_compra → fue TP primero
  - Si open < precio_compra → fue SL primero
- Si al cierre (16:00 ET) no tocó ni TP ni SL → venta al mercado al cierre

### TP/SL óptimos actuales
- **TP: 4.6%**
- **SL: 0.1%**

## 7. Restricciones

- Una sola posición abierta a la vez (nunca más de 1 acción simultánea)
- Solo operar en horario de sesión regular US: 9:30–16:00 ET
- Solo acciones del grupo de 7 seleccionadas
- No operar si SPY < MA200

## 8. Datos necesarios

Para cada uno de los 7 tickers + SPY:
- **OHLCV diario**: open, high, low, close, volume — mínimo 200 días de histórico
- **Intraday 1min** (opcional, para backtesting): barras de 9:30 a 16:00 ET

## 9. Servidor Python — endpoints relevantes

- `GET /status` — estado conexión TWS
- `GET /ticker?ticker=X&daily_days=400&intraday_days=0` — datos diarios desde IBKR
- `GET /db/intraday?ticker=X&days=180` — intraday desde SQLite
- `GET /db/daily?ticker=X&days=400` — diarios desde SQLite (incluye volume)
- `GET /db/status` — días acumulados por ticker
- `GET /db/download_now` — descarga manual

El servidor guarda volume en la tabla daily (v1.4: columna `volume REAL` añadida).

## 10. Cambios de v1.0 a v1.4 (acumulados)

| Versión | Cambio |
|---------|--------|
| v1.0 | Base: RSI(10) Wilder, compra RSI más bajo, TP/SL fijos |
| v1.1 | Filtro SPY MA200: no operar si SPY < MA200 |
| v1.2 | Score dinámico para selección de grupo, universo 50, SQLite |
| v1.3 | Correcciones: filtro horario 9:30-16:00, fix NaN, optimizador usa período activo |
| v1.4 | Score compuesto de entrada: RSI_norm × (1+Dist_MA20) × Vol_rel |

## 11. Flujo diario resumido

```
1. A las ~16:00 ET, obtener cierre de SPY y los 7 tickers
2. Verificar: ¿SPY > MA200? Si no → no operar hoy
3. Para cada ticker, calcular:
   a. RSI(10) Wilder
   b. MA20 del precio
   c. MA20 del volumen
   d. Score = RSI10_norm × (1 + Dist_MA20) × Vol_rel
4. Seleccionar el ticker con score más alto
5. Comprar al cierre (orden de mercado o límite cerca del cierre)
6. Colocar órdenes bracket para D+1:
   - Límite de venta (TP) a precio_compra × 1.046
   - Stop de venta (SL) a precio_compra × 0.999
7. D+1: si ninguna orden ejecutada al cierre → vender al mercado
```
