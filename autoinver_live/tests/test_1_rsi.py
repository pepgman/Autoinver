#!/usr/bin/env python3
"""
AutoInver Live — test_1_rsi.py
Verifica el cálculo de RSI(10) Wilder y el score compuesto v1.4 con datos sintéticos.
NO necesita IB Gateway ni conexión a internet.
Uso: python tests/test_1_rsi.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ─── COLORES ──────────────────────────────────────────────────────────────────
GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

passed = 0; failed = 0

def ok(msg):   global passed; passed += 1; print(f"  {GREEN}✓{RESET} {msg}")
def fail(msg): global failed; failed += 1; print(f"  {RED}✗ FALLO: {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}⚠ {msg}{RESET}")

# ─── TESTS RSI ────────────────────────────────────────────────────────────────

print(f"\n{BOLD}{'─'*50}{RESET}")
print(f"{BOLD}  TEST 1/7 — CÁLCULO RSI WILDER + SCORE v1.4{RESET}")
print(f"{BOLD}{'─'*50}{RESET}")
print("  Sin Gateway. Verifica la fórmula matemática.\n")

from modules.signal import calc_rsi_wilder, calc_composite_score

# ── 1.1 Precio estático → RSI ~50 ────────────────────────────────────────────
print("  [1.1] Precio estático (sin movimiento)...")
closes = [100.0] * 50
rsi = calc_rsi_wilder(closes)
if 45 <= rsi <= 55:
    ok(f"RSI precio estático = {rsi:.2f} (esperado ~50)")
else:
    fail(f"RSI precio estático = {rsi:.2f} (esperado entre 45 y 55)")

# ── 1.2 Subida continua → RSI > 80 ───────────────────────────────────────────
print("  [1.2] Subida continua...")
closes = [100.0 + i for i in range(50)]
rsi = calc_rsi_wilder(closes)
if rsi > 80:
    ok(f"RSI subida continua = {rsi:.2f} (esperado >80)")
else:
    fail(f"RSI subida continua = {rsi:.2f} (esperado >80)")

# ── 1.3 Bajada continua → RSI < 20 ───────────────────────────────────────────
print("  [1.3] Bajada continua...")
closes = [150.0 - i for i in range(50)]
rsi = calc_rsi_wilder(closes)
if rsi < 20:
    ok(f"RSI bajada continua = {rsi:.2f} (esperado <20)")
else:
    fail(f"RSI bajada continua = {rsi:.2f} (esperado <20)")

# ── 1.4 RSI siempre entre 0 y 100 ────────────────────────────────────────────
print("  [1.4] RSI siempre en rango [0, 100]...")
import random
random.seed(42)
closes = [100 + random.uniform(-5, 5) for _ in range(100)]
rsi = calc_rsi_wilder(closes)
if 0 <= rsi <= 100:
    ok(f"RSI con datos aleatorios = {rsi:.2f} (en rango [0,100])")
else:
    fail(f"RSI fuera de rango: {rsi:.2f}")

# ── 1.5 Datos insuficientes → excepción ──────────────────────────────────────
print("  [1.5] Datos insuficientes → debe lanzar excepción...")
try:
    calc_rsi_wilder([100.0, 101.0, 99.0])  # solo 3 datos, necesita >10
    fail("Debería haber lanzado ValueError con datos insuficientes")
except ValueError as e:
    ok(f"ValueError capturado correctamente: {e}")
except Exception as e:
    fail(f"Excepción inesperada: {e}")

# ── 1.6 Período personalizado ─────────────────────────────────────────────────
print("  [1.6] RSI con período 14 (estándar)...")
import random
random.seed(99)
closes_mixed = [100 + random.uniform(-3, 3) for _ in range(60)]
rsi_10 = calc_rsi_wilder(closes_mixed, period=10)
rsi_14 = calc_rsi_wilder(closes_mixed, period=14)
if rsi_10 != rsi_14:
    ok(f"RSI(10)={rsi_10:.2f} ≠ RSI(14)={rsi_14:.2f} (períodos distintos dan resultados distintos)")
else:
    fail(f"RSI(10) y RSI(14) coinciden con datos mixtos — revisar fórmula")

# ─── TESTS SCORE COMPUESTO v1.4 ──────────────────────────────────────────────

print(f"\n{BOLD}  SCORE COMPUESTO v1.4{RESET}\n")

# ── 1.7 Score con datos sintéticos — bajada reciente ─────────────────────────
print("  [1.7] Score con bajada reciente (RSI bajo, precio < MA20)...")
random.seed(42)
# 30 barras normales + 10 de bajada → RSI bajo + precio < MA20
bars = []
price = 100.0
for i in range(30):
    price = round(price * (1 + random.gauss(0, 0.01)), 4)
    bars.append({"close": price, "volume": random.randint(1_000_000, 5_000_000)})
for i in range(10):
    price = round(price * 0.97, 4)  # -3% diario
    bars.append({"close": price, "volume": random.randint(3_000_000, 8_000_000)})

result = calc_composite_score(bars)
if result:
    ok(f"Score={result['score']:.4f} RSI={result['rsi']:.2f} "
       f"Dist_MA20={result['dist_ma20']:+.4f} Vol_rel={result['vol_rel']:.2f}")
    if result['rsi'] < 30:
        ok(f"RSI bajo tras bajada: {result['rsi']:.2f} < 30")
    else:
        warn(f"RSI esperado < 30, got {result['rsi']:.2f}")
    if result['dist_ma20'] > 0:
        ok(f"Precio por debajo de MA20: Dist_MA20={result['dist_ma20']:+.4f} > 0")
    else:
        warn(f"Dist_MA20 esperado > 0, got {result['dist_ma20']:.4f}")
else:
    fail("calc_composite_score retornó None con datos válidos")

# ── 1.8 Score con datos sintéticos — subida reciente ─────────────────────────
print("  [1.8] Score con subida reciente (RSI alto, precio > MA20)...")
random.seed(42)
bars2 = []
price2 = 100.0
for i in range(30):
    price2 = round(price2 * (1 + random.gauss(0, 0.01)), 4)
    bars2.append({"close": price2, "volume": random.randint(1_000_000, 5_000_000)})
for i in range(10):
    price2 = round(price2 * 1.03, 4)  # +3% diario
    bars2.append({"close": price2, "volume": random.randint(1_000_000, 3_000_000)})

result2 = calc_composite_score(bars2)
if result2:
    ok(f"Score={result2['score']:.4f} RSI={result2['rsi']:.2f} "
       f"Dist_MA20={result2['dist_ma20']:+.4f} Vol_rel={result2['vol_rel']:.2f}")
    if result and result2['score'] < result['score']:
        ok(f"Score bajada ({result['score']:.4f}) > score subida ({result2['score']:.4f}) — correcto")
    else:
        warn(f"Score bajada debería ser > score subida")
else:
    fail("calc_composite_score retornó None con datos válidos")

# ── 1.9 Score sin volumen → Vol_rel = 1 ──────────────────────────────────────
print("  [1.9] Score sin datos de volumen → Vol_rel debe ser 1...")
bars_no_vol = [{"close": 100.0 + random.gauss(0, 1), "volume": 0} for _ in range(40)]
result3 = calc_composite_score(bars_no_vol)
if result3 and result3['vol_rel'] == 1.0:
    ok(f"Vol_rel = {result3['vol_rel']} (neutral sin datos de volumen)")
elif result3:
    fail(f"Vol_rel esperado 1.0, got {result3['vol_rel']}")
else:
    fail("calc_composite_score retornó None")

# ── 1.10 Score con datos insuficientes → None ────────────────────────────────
print("  [1.10] Score con datos insuficientes → debe retornar None...")
result4 = calc_composite_score([{"close": 100.0, "volume": 1000}] * 10)
if result4 is None:
    ok("calc_composite_score retorna None con < 21 barras")
else:
    fail(f"Debería retornar None con 10 barras, got score={result4['score']}")

# ── 1.11 Score con volumen alto → Vol_rel > 1 ────────────────────────────────
print("  [1.11] Score con volumen alto hoy → Vol_rel > 1...")
random.seed(123)
bars_hv = []
for i in range(39):
    bars_hv.append({"close": 100.0 + random.gauss(0, 1), "volume": 2_000_000})
# Último día con volumen 3x
bars_hv.append({"close": 98.0, "volume": 6_000_000})
result5 = calc_composite_score(bars_hv)
if result5 and result5['vol_rel'] > 1.5:
    ok(f"Vol_rel = {result5['vol_rel']:.2f} (volumen alto hoy correctamente detectado)")
elif result5:
    warn(f"Vol_rel = {result5['vol_rel']:.2f} — esperado > 1.5 con volumen 3x")
else:
    fail("calc_composite_score retornó None")

# ─── RESULTADO ────────────────────────────────────────────────────────────────
print(f"\n{'─'*50}")
print(f"  {GREEN}✓ Pasados: {passed}{RESET}  {RED}✗ Fallados: {failed}{RESET}")
if failed == 0:
    print(f"\n  {GREEN}{BOLD}✓ RSI Wilder + Score v1.4 correctos — continúa con test_2_conexion.py{RESET}\n")
else:
    print(f"\n  {RED}{BOLD}✗ Hay errores — revisar modules/signal.py{RESET}\n")
    sys.exit(1)
