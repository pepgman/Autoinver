# =============================================================================
# Connors Live — main.py
# Punto de entrada: scheduler + API server.
# Uso: python main.py
# =============================================================================

import threading
import time
import logging
import sys

from config import PAPER_MODE, LOG_PATH, LOG_LEVEL, API_HOST, API_PORT
import db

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
    mode = "PAPER (puerto 4002)" if PAPER_MODE else "REAL"
    logger.info("=" * 60)
    logger.info(f"  Connors Live — RSI(2) ETF Mean Reversion")
    logger.info(f"  Modo: {mode}")
    logger.info(f"  Dashboard: http://localhost:{API_PORT}")
    logger.info("=" * 60)

    db.init_db()

    from scheduler import start_scheduler
    scheduler = start_scheduler()

    if scheduler is None:
        logger.critical("Scheduler no pudo iniciar — verifique TWS")
        sys.exit(1)

    from api_server import start_api
    api_thread = threading.Thread(target=start_api, name="APIServer", daemon=True)
    api_thread.start()
    logger.info(f"API server en http://{API_HOST}:{API_PORT}")

    logger.info("Sistema corriendo. Ctrl+C para detener.")
    try:
        while True:
            time.sleep(60)
            if not api_thread.is_alive():
                logger.warning("API thread caído — reiniciando")
                api_thread = threading.Thread(target=start_api, name="APIServer", daemon=True)
                api_thread.start()
    except KeyboardInterrupt:
        logger.info("\nDeteniendo Connors Live...")
        from modules.connection import conn_manager
        conn_manager.disconnect()
        logger.info("Connors Live detenido.")


if __name__ == "__main__":
    main()
