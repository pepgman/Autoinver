#!/usr/bin/env python3
"""
AutoInver Live — reset_db.py
Limpia la base de datos antes de empezar a operar en real.
Borra todos los datos de test manteniendo la estructura de tablas.
Uso: python reset_db.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GREEN = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
BOLD  = "\033[1m";  RESET = "\033[0m"

import db
from config import DB_PATH, PAPER_MODE

print(f"\n{BOLD}{'═'*50}{RESET}")
print(f"{BOLD}  AutoInver Live — Reset Base de Datos{RESET}")
print(f"{'═'*50}")
print(f"  Fichero: {DB_PATH}")
print(f"  Modo:    {'PAPER' if PAPER_MODE else 'REAL'}")
print(f"\n  {YELLOW}Esto borrará TODOS los datos:{RESET}")
print(f"  - Trades (historial de operaciones)")
print(f"  - Señales diarias")
print(f"  - Órdenes")
print(f"  - Estado del sistema")
print(f"  - Log de eventos")
print(f"\n  Las tablas se mantienen — solo se borran los datos.")

resp = input(f"\n  Escribe 'confirmar' para continuar: ").strip().lower()

if resp != 'confirmar':
    print(f"\n  {YELLOW}Cancelado.{RESET}\n")
    sys.exit(0)

db.init_db()

with db.get_db() as conn:
    conn.execute("DELETE FROM trades")
    conn.execute("DELETE FROM signals")
    conn.execute("DELETE FROM orders")
    conn.execute("DELETE FROM system_state")
    conn.execute("DELETE FROM event_log")

    # Verificar que todo está vacío
    counts = {}
    for table in ["trades", "signals", "orders", "system_state", "event_log"]:
        row = conn.execute(f"SELECT COUNT(*) as n FROM {table}").fetchone()
        counts[table] = row["n"]

print(f"\n  {GREEN}Base de datos limpiada:{RESET}")
for table, n in counts.items():
    status = f"{GREEN}✓{RESET}" if n == 0 else f"{RED}✗ {n} filas{RESET}"
    print(f"  {status} {table}")

print(f"\n  {GREEN}{BOLD}✓ BD lista para producción{RESET}")
print(f"  Arranca el sistema con: python main.py\n")
