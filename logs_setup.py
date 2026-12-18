"""Write error details to logs/app.log, so users see a friendly message instead of a stack trace."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).parent / "logs"


def setup_logging() -> logging.Logger:
    log = logging.getLogger("contract_finder")
    if not log.handlers:  # Streamlit reruns the script often; add the handler only once
        LOG_DIR.mkdir(exist_ok=True)
        handler = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    return log
