"""Other processes that take turns to write: started anew, they import this module by its name."""

import time
from multiprocessing.synchronize import Barrier, Event
from pathlib import Path

from app.platform.write_queue import WriteQueue


def hold(path: Path, has: Event, ends: Event) -> None:
    """Has the turn until it is told, or killed."""
    with WriteQueue(path, "core.sqlite").turn():
        has.set()
        ends.wait(30)


def write(path: Path, counts: Path, name: str, begin: Barrier) -> None:
    """Takes turns for a second, from the moment all are there, and writes down how many."""
    queue, done = WriteQueue(path, "core.sqlite"), 0
    begin.wait(10)
    until = time.monotonic() + 1.0
    while time.monotonic() < until:
        with queue.turn(10):
            time.sleep(0.001)
        done += 1
    (counts / name).write_text(str(done))
