"""utils/logger.py – Structured logging for VigilBot."""

import logging
import logging.handlers
import os


def setup_logging():
    os.makedirs("logs", exist_ok=True)

    fmt = logging.Formatter(
        "[%(asctime)s] [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(logging.INFO)

    # Console
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    root.addHandler(ch)

    # Rotating file
    fh = logging.handlers.RotatingFileHandler(
        "logs/vigil.log", maxBytes=5_000_000, backupCount=5
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    # Silence noisy libraries
    for lib in ("discord", "aiosqlite", "asyncio"):
        logging.getLogger(lib).setLevel(logging.WARNING)
