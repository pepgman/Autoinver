# =============================================================================
# AutoInver Live — main.py
# Punto de entrada: arranca el scheduler y el API server en paralelo.
# Uso: python main.py
# =============================================================================

import threading
import time
import logging
import sys

from config import PAPER_MODE, LOG_PATH, LOG_LEVEL, API_HOST, API_PORT
import db

# ─── LOGGING ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(name)s] %(levelname)s — %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler(sys.stdout),
    ]
)
logger = logging.getLogger(__name__)


def main():
    mode = "PAPER (puerto 4002)" if PAPER_MODE else "REAL (puerto 7496)"
    logger.info("=" * 60)
    logger.info(f"  AutoInver Live")
    logger.info(f"  Modo: {mode}")
    logger.info(f"  Dashboard: http://localhost:{API_PORT}")
    logger.info("=" * 60)

    # Inicializar base de datos
    db.init_db()

    # Arrancar scheduler (incluye conexión TWS + reconciliación)
    from scheduler import start_scheduler
    scheduler = start_scheduler()

    if scheduler is None:
        logger.critical("Scheduler no pudo iniciar — verifique que TWS esté abierto")
        sys.exit(1)

    # Arrancar API server en hilo separado (no bloqueante)
    from api_server import start_api
    api_thread = threading.Thread(target=start_api, name="APIServer", daemon=True)
    api_thread.start()
    logger.info(f"API server disponible en http://{API_HOST}:{API_PORT}")

    # Mantener el proceso vivo
    logger.info("Sistema corriendo. Ctrl+C para detener.")
    try:
        while True:
            time.sleep(60)
            # Health check periódico
            if not api_thread.is_alive():
                logger.warning("API thread caído — reiniciando")
                api_thread = threading.Thread(target=start_api, name="APIServer", daemon=True)
                api_thread.start()

    except KeyboardInterrupt:
        logger.info("\nDeteniendo AutoInver Live...")
        from modules.connection import conn_manager
        conn_manager.disconnect()
        logger.info("AutoInver Live detenido correctamente.")


if __name__ == "__main__":
    main()
