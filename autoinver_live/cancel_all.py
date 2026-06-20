import time
from modules.connection import conn_manager

app = conn_manager.connect()
time.sleep(3)

print("Cancelando órdenes 8, 9, 10...")
for oid in [8, 9, 10]:
    try:
        try:
            app.cancelOrder(oid, "")
        except TypeError:
            app.cancelOrder(oid)
        print(f"  Orden {oid} cancelada")
    except Exception as e:
        print(f"  Orden {oid}: {e}")

time.sleep(3)
print("Hecho")
conn_manager.disconnect()