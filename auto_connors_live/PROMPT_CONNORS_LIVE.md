# Connors Live — Prompt de implementación

## Reglas del proyecto

- **No inventar nada.** Verificar siempre antes de implementar.
- **Pedir permiso** antes de hacer cambios.
- **No mentir.** Si no sabes algo, dilo.
- **Un cambio a la vez.** Nunca romper funcionalidad existente.
- **Conciso.** Optimizar tiempo y tokens.
- **Archivos completos**, no snippets para pegar manualmente.
- **Soluciones verificadas.** No entregar nada sin validar.

---

## Qué es Connors Live

Motor de ejecución en paper trading para la estrategia **AutoInver v3** (RSI(2) Connors mean reversion sobre ETFs). El backtest está validado y produce +133.8% en 5 años (18.5% CAGR) vs SPY buy & hold +61.6%.

Debe convivir en paralelo con **autoinver_live** (v1.4, RSI(10) con acciones) en el mismo servidor Ubuntu y la misma cuenta paper de IBKR.

---

## Algoritmo exacto (validado en backtest)

### Universo
22 ETFs: SPY, QQQ, DIA, IWM, MDY, RSP, XLF, XLK, XLE, XLV, XLI, XLU, XLP, XLY, XLB, SMH, XBI, KRE, XRT, XHB, IYR, VNQ

### Señal de entrada (evaluar cada día ~15:50 ET)
1. Calcular RSI Wilder período 2 para cada ETF usando datos de cierre
2. Si RSI(2) < 10 → candidato
3. Si hay múltiples candidatos, ordenar por RSI más bajo (más sobrevendido)
4. Abrir hasta **2 posiciones simultáneas**
5. Capital se divide equitativamente entre **slots libres** (siempre reservar para max_pos=2, incluso si hay 1 solo candidato → asignar capital/2, no capital/1)
6. Entrada con orden **MOC (Market on Close)**

### Señal de salida (evaluar cada día ~15:45 ET, por prioridad)
1. RSI(2) > 70 → cerrar con MOC SELL
2. Días en posición ≥ 10 → cerrar con MOC SELL

### Filtros
**Ninguno.** MA200 OFF, VIX OFF, IBS OFF.

### Gestión de riesgo
- **Sin stop loss** (el MAX_DAYS=10 actúa como stop temporal)
- **Sin TP automático** — la salida es solo por RSI > 70 o MAX_DAYS
- **No usar bracket orders** como v1.4 — aquí no hay TP/SL de precio
- Compounding: ganancias se reinvierten

### RSI Wilder período 2 — implementación exacta
```python
def rsi_wilder(closes, period=2):
    n = len(closes)
    result = [None] * n
    if n < period + 1:
        return result
    avg_g = avg_l = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            avg_g += d
        else:
            avg_l -= d
    avg_g /= period
    avg_l /= period
    result[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        result[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1 + avg_g / avg_l)
    return result
```

---

## Infraestructura existente (no modificar)

### Servidor
- Ubuntu Linux, IP 192.168.1.81, usuario `pep`
- IB Gateway corriendo en puerto **4002**, gestionado por IBC 3.23.0
- Cuenta paper: **DUP444808**

### AutoInver Live v1.4 (ya corriendo, NO tocar)
- Directorio: `/home/pep/Autoinver/autoinver_live/`
- Servicio systemd: `autoinver_live`
- ClientId: **42**
- ClientId data server: **43**
- Puerto API: 5000

### Connors Live (a crear)
- Directorio: `/home/pep/Autoinver/connors_live/`
- Servicio systemd: `connors_live`
- ClientId: **44**
- Puerto API: **5004** (5000=v1.4 API, 5001=v1.4 data, 5003=v3 backtest)
- Capital asignado: **$10,000**

---

## Datos de precios

Usar **Polygon.io** para obtener los precios de cierre diarios de los 22 ETFs. El sistema de backtest ya usa la librería `massive` para esto. El servidor de backtest v3 tiene los datos en DuckDB.

Para calcular RSI(2) se necesitan mínimo los últimos 10 días de cierres de cada ETF. Descargar cada día antes de calcular la señal.

---

## Diferencias clave con v1.4

| Aspecto | v1.4 (autoinver_live) | Connors Live |
|---|---|---|
| Estrategia | RSI(10) score compuesto | RSI(2) Wilder < 10 |
| Universo | 7 acciones (variable) | 22 ETFs (fijo) |
| Entrada | MOC BUY | MOC BUY |
| Salida | Bracket TP/SL (D+1) | MOC SELL por RSI>70 o MAX_DAYS |
| Max posiciones | 1 | 2 |
| Stop loss | SL en bracket | No hay |
| Take profit | TP en bracket | No hay (sale por RSI) |
| Capital | Variable | $10,000 fijo |
| ClientId | 42 | 44 |

La diferencia más importante: **v1.4 usa bracket orders (TP+SL automáticos en IBKR)** y la posición se gestiona sola al día siguiente. **Connors Live NO usa brackets** — cada día a las 15:45 ET debe evaluar si cerrar posiciones abiertas (RSI>70 o días≥10) y enviar MOC SELL si procede.

---

## Flujo diario esperado

```
15:40 ET → Descargar precios de cierre parciales de los 22 ETFs (Polygon.io)
15:45 ET → SALIDAS: Para cada posición abierta, calcular RSI(2).
           Si RSI(2) > 70 o días >= 10 → enviar MOC SELL
15:50 ET → ENTRADAS: Calcular RSI(2) de los 22 ETFs.
           Si RSI(2) < 10 y hay slots libres → enviar MOC BUY
           Priorizar ETF con RSI más bajo
16:00 ET → Mercado cierra, MOCs se ejecutan
16:05 ET → Verificar fills, actualizar BD
```

Nota: A las 15:40-15:50 los precios de cierre no son definitivos, pero el RSI(2) con valores extremos (<10 o >70) es robusto — una variación de centavos en el cierre no cambia una señal de RSI=5 o RSI=75.

---

## Módulos a desarrollar

### 1. config.py
Parámetros de la estrategia y conexión.

### 2. db.py
SQLite con WAL mode (como v1.4). Tablas:
- `trades`: posiciones abiertas y cerradas (ticker, entry_date, entry_price, exit_date, exit_price, allocated, days_held, exit_reason, pnl)
- `signals`: log de señales diarias (date, candidates JSON, selected, rsi_value)
- `capital`: capital virtual tracking

### 3. modules/data.py
Descarga de precios de los 22 ETFs desde Polygon.io. Debe obtener los últimos 10 días de cierres para calcular RSI(2).

### 4. modules/signal.py
Calcula RSI(2) Wilder para cada ETF y genera candidatos (RSI < 10), ordenados por RSI más bajo.

### 5. modules/execution.py
Envía órdenes MOC a IBKR via IB Gateway. Gestiona fills.

### 6. modules/connection.py
Conexión al IB Gateway (puerto 4002, clientId 44). Reutilizar el patrón de v1.4.

### 7. scheduler.py
While-sleep loop (NO APScheduler — dio problemas en v1.4). Jobs diarios lun-vie en hora ET.

### 8. main.py
Punto de entrada. Arranca conexión, scheduler, y opcionalmente API/dashboard.

### 9. api_server.py + dashboard
Flask en puerto 5004. Dashboard HTML mostrando: posiciones abiertas, historial de trades, señales del día, equity curve, métricas.

---

## Archivos adjuntos que se proporcionarán

El usuario te pasará los archivos actuales de autoinver_live (v1.4) como referencia para reutilizar patrones de:
- Conexión a IB Gateway
- Envío de órdenes MOC
- Gestión de fills
- Scheduler while-sleep
- Systemd service
- SQLite con WAL

**NO modificar ningún archivo de autoinver_live.** Solo usar como referencia.

---

## Orden de implementación sugerido

1. **config.py + db.py** — Base de datos y parámetros
2. **modules/data.py** — Descarga de precios Polygon.io
3. **modules/signal.py** — Cálculo RSI(2) y generación de señales
4. **modules/connection.py + execution.py** — Conexión IBKR y órdenes MOC
5. **scheduler.py + main.py** — Orquestación del flujo diario
6. **api_server.py + dashboard** — Monitorización

Cada paso: implementar, probar, validar con el usuario, siguiente paso.

---

## Tests de validación

Antes de poner en marcha:
1. Verificar que RSI(2) calculado coincide con el backtest v3 para las mismas fechas
2. Verificar que las órdenes MOC se envían y ejecutan correctamente en paper
3. Verificar que no interfiere con v1.4 (clientIds separados)
4. Verificar que el scheduler dispara a las horas correctas ET
5. Ejecutar un ciclo completo: señal → orden → fill → registro en BD
