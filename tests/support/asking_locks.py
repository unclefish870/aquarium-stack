"""A process that asks for a lock (DAT-10): it is started anew and imports this by module name."""

import time
from pathlib import Path

from app.platform import locks


def ask(path: str, stop: float) -> None:
    """Asks whether the lock is held, again and again until `stop`."""
    while time.monotonic() < stop:
        locks.is_held(Path(path))
