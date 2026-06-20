# AutoInver Live v1.4

Sistema de trading algorítmico live de reversión a la media. Selecciona diariamente la acción con mayor score compuesto (sobrevendida + caída + volumen) de un grupo de 7 tickers, compra al cierre y vende al día siguiente por TP/SL.

## Algoritmo v1.4 — Score compuesto de entrada

Cada día al cierre, para cada uno de los 7 tickers del grupo:

```
Score = RSI10_norm × (1 + Dist_MA20) × Vol_rel
```

- **RSI10_norm** = `(100 - RSI(10)) / 100` — más alto = más sobrevendido
- **Dist_MA20** = `(MA20 - close) / MA20` — positivo = precio debajo de su media 20d
- **Vol_rel** = `volume_hoy / volume_MA20` — más alto = más volumen que lo habitual

Se compra el ticker con el score más alto al cierre (orden MOC). Se vende al día siguiente cuando toca TP o SL (bracket OCA nativo de IBKR).

## Estructura

```
autoinver_live/
├── config.py              ← Parámetros (TP, SL, universo, capital...)
├── db.py                  ← SQLite: trades, señales, estado
├── main.py                ← Punto de entrada (arranca todo)
├── scheduler.py           ← 5 jobs diarios APScheduler (US/Eastern)
├── api_server.py          ← Flask REST API (localhost:5000)
├── requirements.txt
├── modules/
│   ├── connection.py      ← Conexión IB Gateway + reconexión automática
│   ├── signal.py          ← Score compuesto v1.4 + RSI Wilder
│   ├── filters.py         ← SPY MA200, earnings, volumen, capital
│   ├── execution.py       ← Órdenes MOC + bracket OCA
│   └── risk.py            ← Límites de pérdida diaria/semanal
├── dashboard/
│   └── index.html         ← Dashboard (abrir en navegador)
└── tests/
    ├── test_1_rsi.py      ← RSI + score compuesto (sin Gateway)
    ├── test_2_mock.py      ← Conexión mock
    ├── test_3_mock.py      ← Datos + score mock
    ├── test_4_mock.py      ← Filtros mock
    ├── test_5_mock.py      ← Órdenes mock
    ├── test_6_mock.py      ← Bracket mock
    ├── test_7_mock.py      ← Flujo completo mock
    ├── test_mock.py        ← Suite completa mock (todo en uno)
    ├── test_2_conexion.py  ← Conexión real (requiere Gateway)
    ├── test_3_datos.py     ← Datos reales (requiere Gateway)
    ├── test_4_filtros.py   ← Filtros reales (requiere Gateway)
    ├── test_5_ordenes.py   ← Órdenes reales (requiere Gateway)
    ├── test_6_bracket.py   ← Bracket real (requiere Gateway)
    ├── test_7_flujo.py     ← Flujo completo real (requiere Gateway)
    └── reset_db.py         ← Limpiar BD antes de producción
```

## Instalación

### 1. Pre-requisitos
- IB Gateway instalado y abierto (o TWS)
- Cuenta paper configurada
- IB API habilitada: Configure → Settings → API
  - ✓ Enable ActiveX and Socket Clients
  - Puerto: 4002 (IB Gateway paper)
  - ✓ Allow connections from localhost only

### 2. IB API Python
Descargar de https://interactivebrokers.github.io/tws-api/ e instalar:
```bash
cd TWS API/source/pythonclient
python setup.py install
```

### 3. Dependencias Python
```bash
pip install -r requirements.txt
```

### 4. Configuración
Editar `config.py`:
- `UNIVERSE` — las 7 acciones del grupo validado por backtest
- `TAKE_PROFIT_PCT` / `STOP_LOSS_PCT` — del backtest optimizado
- `PAPER_MODE = True` — siempre True hasta validar

Valores actuales del backtest v1.4: grupo CRWD, AMD, LYFT, NU, CELH, IONQ, ZM con TP=4.6% y SL=0.1%.

## Tests

### Tests mock (sin Gateway)
```bash
python tests/test_mock.py          # suite completa

# O uno a uno:
python tests/test_1_rsi.py         # RSI + score compuesto
python tests/test_2_mock.py        # conexión
python tests/test_3_mock.py        # datos + score
python tests/test_4_mock.py        # filtros
python tests/test_5_mock.py        # órdenes
python tests/test_6_mock.py        # bracket
python tests/test_7_mock.py        # flujo completo
```

### Tests con Gateway (requiere IB Gateway abierto)
```bash
python tests/reset_db.py           # limpiar BD de datos de test
python tests/test_2_conexion.py    # conexión real
python tests/test_3_datos.py       # datos reales
python tests/test_4_filtros.py     # filtros reales
python tests/test_5_ordenes.py     # orden real (pide confirmación)
python tests/test_6_bracket.py     # verifica bracket y cancela
python tests/test_7_flujo.py       # flujo completo con datos reales
```

## Ejecución

```bash
# Con IB Gateway abierto y cuenta paper activa:
python main.py
```

Luego abrir `dashboard/index.html` en el navegador.

## Flujo diario automatizado

| Hora ET | Job | Acción |
|---------|-----|--------|
| 15:50   | Calcular señal | Score v1.4 de 7 tickers + filtros → guarda señal |
| 15:55   | Enviar orden | MOC parent + bracket OCA (TP + SL) |
| 16:05   | Verificar fill | Confirma ejecución MOC → abre trade en BD |
| 09:35   | Morning check | Verifica bracket abierto (D+1) |
| 16:10   | EOD close | Cierra si bracket no ejecutado (D+1) |

## Lógica de selección v1.4

```
Para cada ticker del grupo (7 acciones):
  1. Descargar 400 días de OHLCV
  2. Calcular RSI(10) Wilder
  3. Calcular MA20 del precio y del volumen
  4. Score = RSI10_norm × (1 + Dist_MA20) × Vol_rel
  5. Seleccionar el de mayor score

Entrada:  BUY MOC al cierre del día D
Salida:   Bracket OCA nativo de IBKR el día D+1
          - LMT SELL a precio × (1 + TP%)
          - STP SELL a precio × (1 - SL%)
          - Si ninguno toca al cierre → MKT SELL forzado
```

## Controles de riesgo

- Pérdida diaria > 3% → detener trading (HALT)
- Pérdida semanal > 6% → detener trading (HALT)
- 5+ pérdidas consecutivas → alerta (no detiene)
- Solo 1 posición simultánea
- El HALT persiste entre reinicios (se guarda en BD)
- Reset manual: `POST /api/risk/reset`

## Cambiar a cuenta real

1. Validar en paper durante al menos 1 mes
2. Revisar el historial en el dashboard
3. Cambiar `PAPER_MODE = False` en `config.py`
4. Abrir IB Gateway con cuenta real (puerto 7496)

⚠️  **ADVERTENCIA**: Trading algorítmico con dinero real conlleva riesgo de pérdida. Asegúrate de entender el algoritmo antes de operar en real.
