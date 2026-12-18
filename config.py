"""Read settings from the .env file next to this project (keys stay out of the code)."""

import os
from pathlib import Path

ENV_FILE = Path(__file__).parent / ".env"


def load_env() -> None:
    """Copy KEY=value lines from .env into os.environ (real environment variables win)."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
