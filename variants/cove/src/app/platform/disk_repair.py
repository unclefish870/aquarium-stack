"""Takes changes again after the disk failed, without a restart (DAT-14, CTR-15).

A failed write marks a database, and every change is refused from then on
(platform/shared_sync.py). The worker process tries regularly to repair it: a disk that was only
gone for a moment, or full, costs the program less than a minute. While it still fails, reading
goes on, `health` is unhealthy and every try waits for the next one.
"""

import logging
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path

from app.kernel.errors import AppError
from app.kernel.events import Event
from app.platform import database_engine

# How often the worker process looks; without a mark that is one look at a file in memory.
SECONDS = 30

logger = logging.getLogger(__name__)


def repairing(databases: Sequence[Path], paused: Callable[[], bool]) -> Callable[[], None]:
    """The step that repairs every marked database.

    Args:
        databases: The databases of the program.
        paused: Whether a restore runs, which brings other files.
    """
    failed: dict[Path, str] = {}  # what was logged, so that a lasting failure is one event

    def step() -> None:
        for database in databases:
            if paused() or not database_engine.needs_repair(database):
                failed.pop(database, None)
                continue
            try:
                if not database_engine.repair(database):
                    continue
            except (AppError, sqlite3.Error, OSError) as error:
                if failed.get(database) != str(error):
                    failed[database] = str(error)
                    extra = {"file": database.name, "detail": str(error)}
                    logger.error(Event.DATABASE_REPAIR_FAILED, extra=extra)
                continue
            failed.pop(database, None)
            logger.warning(Event.DATABASE_DISK_REPAIRED, extra={"file": database.name})

    return step


class DiskProbe:
    """Healthy while no database is marked: every change can be kept.

    Args:
        name: The name of the check.
        databases: The databases of the program.
    """

    def __init__(self, name: str, databases: Sequence[Path]) -> None:
        self.name = name
        self._databases = databases

    def healthy(self) -> bool:
        """Looks at the marks, files in memory."""
        return not any(database_engine.needs_repair(database) for database in self._databases)
