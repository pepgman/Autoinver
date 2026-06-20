# AutoInver — Control de Versiones

## Reglas
- Un solo cambio por versión
- Cada versión se compara contra la anterior con mismos datos y grupo fijo
- Si mejora → se convierte en nueva base
- Si empeora → se descarta

## Métricas de comparación
- Retorno total (30d, 52d, 100d, 200d)
- Win rate
- Max drawdown
- Retorno/operación media

---

## v1.0 — Base
**Archivo:** `autoinver_v1.0_base.html`
**Fecha:** 2026-03-15
**Cambio:** Versión base de referencia

**Algoritmo:**
- Señal: RSI(10) Wilder sobre cierres diarios
- Universo: 7 acciones seleccionadas del S&P 500
- Entrada: compra al cierre del día con RSI más bajo
- Salida: día siguiente — high ≥ TP → venta al TP exacto · low ≤ SL → venta al SL exacto · ambos → open decide · ninguno → cierre
- Datos: Yahoo Finance OHLC diario (fallback sintético determinista)
- Períodos evaluados: 52, 100, 200 y 365 días
- Optimizador: grid search TP/SL 0.1%→3.0% paso 0.1% (900 combinaciones) sobre 52 días

**Resultados de referencia:** pendiente de ejecutar con grupo fijo

---

## v1.1 — Filtro tendencia S&P 500
**Archivo:** `autoinver_v1.1_spy_filter.html`
**Fecha:** 2026-03-15
**Cambio:** Solo opera si SPY cierra por encima de su MA200

**Lógica añadida:**
- Descarga SPY junto con las 7 acciones del grupo
- Calcula la media móvil simple de 200 días sobre SPY
- Si SPY < MA200 ese día → no se abre posición (día filtrado)
- Los días filtrados se muestran en el KPI de operaciones
- El optimizador también aplica el filtro

**Hipótesis:** En mercados bajistas (SPY < MA200) la reversión a la media es menos fiable. Filtrar estos días debería reducir pérdidas y mejorar el win rate aunque reduzca el número de operaciones.

**Resultados:** pendiente de ejecutar

---

## v1.2 — Score dinámico + universo 50 candidatas
**Archivo:** `autoinver_v1.2_dynamic_score.html`
**Servidor:** `autoinver_ibkr_server.py` v2
**Fecha:** 2026-03-16
**Cambio:** Score dinámico calculado con datos reales. Universo ampliado a 50 candidatas. SQLite para persistencia de intraday.

**Algoritmo de score (selección de grupo):**
`Score = MRR × Beta × RSI_vol × ATR_norm × (1 - Corr_media)`

- **MRR**: % días que RSI<35 → precio sube al día siguiente
- **Beta**: covarianza(ticker, SPY) / varianza(SPY) — últimos 60 días
- **RSI_vol**: desviación estándar del RSI(10) histórico
- **ATR_norm**: ATR(14) / precio — rango diario relativo
- **Corr_media**: correlación media con las otras candidatas (penaliza grupos muy correlacionados)

**Universo:** 50 acciones S&P 500 con beta > 1.2, volumen > 5M, precio > 15$

**Resultados:** pendiente de ejecutar

---

## v1.3 — Correcciones backtest: horario sesión + NaN + optimizador histórico completo
**Archivo:** `autoinver_v1.3_dynamic_score.html`
**Fecha:** 2026-03-16
**Cambio:** Tres correcciones al motor de backtest y optimizador

**Correcciones aplicadas:**

1. **Filtro horario sesión diurna (9:30–16:00 ET)**
   - Las barras de 1min se filtran a `time >= '09:30' && time <= '15:59'`
   - Antes: se usaban barras de pre-market y post-market para detectar TP/SL
   - Después: solo se usan barras dentro de la sesión regular

2. **Bug NaN en día siguiente sin datos**
   - Si el día siguiente no tenía datos OHLC (ticker rezagado), resultado NaN silencioso
   - Corrección: si faltan datos OHLC del día siguiente la operación se salta

3. **Optimizador usa todo el histórico disponible**
   - Antes: `NDAYS = 30` — el optimizador solo usaba los últimos 30 días
   - Después: `NDAYS = curPer` — usa el período activo visible en el dashboard

**Correcciones menores adicionales:**
- Etiqueta de fuente de datos corregida (mostraba "Yahoo" cuando usaba IBKR)
- Scheduler reescrito con `pytz` — 16:35 ET independiente del horario local
- Flag `_download_running` — evita descargas simultáneas

**Resultados:** pendiente de ejecutar

---

## v1.4 — DESCARTADAS → Score compuesto de entrada ✓

### v1.4a — RSI doble período (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** Solo operar si RSI(3) del ticker seleccionado < umbral (35)
**Hipótesis:** Confirmación de sobreventa reciente mejora timing
**Resultado:** Mejor win rate pero menor rentabilidad total. Filtra demasiadas operaciones buenas.
**Decisión:** DESCARTADA

### v1.4b — Filtro de volumen (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** Solo operar si volumen del ticker > media 20 días
**Hipótesis:** Caídas con volumen alto son más propensas a reversión
**Resultado:** Mejor win rate, retorno/op y drawdown, pero filtra 12 de 29 operaciones (41%) → rentabilidad total baja.
**Decisión:** DESCARTADA

### v1.4 — Score compuesto de entrada (APROBADA ✓ — NUEVA BASE)
**Archivo:** `autoinver_v1_4_composite_score.html`
**Servidor:** `autoinver_ibkr_server.py` v3 (añade volumen a daily)
**Fecha:** 2026-03-17
**Cambio:** La selección diaria del ticker a comprar pasa de RSI(10) puro a un score compuesto

**Fórmula de selección diaria:**
`Score_entrada = RSI10_norm × (1 + Dist_MA20) × Vol_rel`

- **RSI10_norm**: `(100 - RSI10) / 100` — más alto = más sobrevendido
- **Dist_MA20**: `(MA20 - close) / MA20` — positivo = precio por debajo de su media 20d
- **Vol_rel**: `volume / volMA20` — más alto = más volumen que su media 20d

**Servidor v3 — cambios:**
- Columna `volume REAL` añadida a tabla `daily` (ALTER TABLE automático en BD existente)
- `historicalData` captura `bar.volume`
- `normalize` incluye volume en barras diarias
- `save_daily` y `/db/daily` incluyen volume

**Grupo:** CRWD, AMD, LYFT, NU, CELH, IONQ, ZM
**TP/SL óptimos:** 4.6% / 0.1%

**Resultados (30d):**
| Métrica | Valor |
|---|---|
| Retorno total | +31.83% |
| Win rate | 34.5% |
| Max drawdown | -0.50% |
| Operaciones | 29 |

**Decisión:** APROBADA — nueva base

**Especificación completa:** `autoinver_v1.4_spec.md`

---

## v1.5 — TODAS DESCARTADAS

### v1.5a — TP/SL dinámicos ATR (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** TP/SL calculados como multiplicador × ATR(14) normalizado de cada ticker
**Hipótesis:** Adaptar TP/SL a la volatilidad de cada ticker mejora resultados
**Resultado:** Peor en todo respecto a v1.4 optimizada.
**Decisión:** DESCARTADA

### v1.5b — Trailing stop (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** SL fijo reemplazado por trailing stop que sube con el precio
**Hipótesis:** Proteger ganancias intradía mejora retorno
**Resultado:** Mejora aparente causada por artefacto de simulación OHLC. Con datos intraday reales, el trailing con SL 0.1% se comporta idéntico al SL fijo — no tiene tiempo de subir en operaciones de 1 día.
**Decisión:** DESCARTADA — mejora no es real

### v1.5c — Mean Reversion Speed (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** Añadir MRS al score: priorizar tickers que históricamente rebotan más rápido tras RSI bajo (ventana 200d)
**Hipótesis:** Tickers con rebotes más rápidos generan mejores resultados
**Resultado:** Resultados prácticamente idénticos a v1.4 — el MRS no cambia la selección del ticker.
**Decisión:** DESCARTADA

### v1.5d — Score ponderado adaptativo (DESCARTADA)
**Fecha:** 2026-03-17
**Cambio:** Pesos automáticos en el score basados en correlación histórica de cada factor con retorno D+1
**Hipótesis:** Ponderar más el factor que mejor predice mejora la selección
**Resultado:** Ligeramente inferior a v1.4. El análisis reveló que RSI pondera 1.53 y el resto 0.82 — confirma que RSI es el factor dominante y los factores extra aportan poco.
**Decisión:** DESCARTADA

### Conclusión v1.5
Todas las mejoras probadas (ATR dinámico, trailing stop, MRS, ponderación adaptativa) no superan a v1.4. El RSI(10) es la señal principal. Los factores adicionales del score compuesto (Dist_MA20, Vol_rel) ayudan marginalmente a desempatar. **v1.4 sigue siendo la base.**

---

## v1.5 — Pendiente
**Cambio propuesto:** por definir
**Nota:** Los filtros que reducen operaciones (RSI3, volumen, trailing) consistentemente bajan rentabilidad. Futuras mejoras deberían cambiar la selección del ticker sin reducir operaciones.
