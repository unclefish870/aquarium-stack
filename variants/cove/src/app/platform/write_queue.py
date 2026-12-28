"""The one queue of everyone who writes the program's databases (DAT-11).

SQLite lets one connection write at a time. Without an order of their own, the others try again and
again, and whoever is unlucky waits for seconds. So every write transaction, whatever thread or
process it is in, stands in one queue first and begins (`BEGIN IMMEDIATE`) once it has its turn; the
core and the program database share the queue, so that a request that writes both never waits for
one while it holds the other.

The turn is a lock of the kernel (`flock`) on a file in memory: it ends with its process, also
after `kill -9`, so nobody waits for a dead writer. The threads of a process wait in the order they
came. Two files keep the order between the processes: a process takes the gate, waits for the turn
behind it, and only then opens the gate; whoever just wrote stands behind the process at the gate.

`flock` cannot wait for a limited time, and a thread must (`patience`): so only one thread of the
process, the fetcher, waits for the kernel's lock, and hands the turn to the thread that waits
longest. A free turn is taken directly, without the fetcher.
"""

import fcntl
import os
import stat
import threading
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.platform.database_transactions import RETRY_SECONDS, DatabaseBusyError
from app.platform.waiting_board import is_request_worker

# How long a job or a command waits for its turn; a request gives up after `RETRY_SECONDS`, well
# before the watcher ends it.
PATIENCE_SECONDS = 60.0
# Every user ID of the group takes the locks (CTR-13).
_LOCK_MODE = 0o660


def patience() -> float:
    """How long this process waits for its turn before the change is given up."""
    return RETRY_SECONDS if is_request_worker() else PATIENCE_SECONDS


def lock_file(path: Path) -> int:
    """Opens a lock file, made when missing, with the rights of the group; the caller closes it."""
    lock = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, _LOCK_MODE)
    try:
        info = os.fstat(lock)
        if info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) != _LOCK_MODE:
            os.fchmod(lock, _LOCK_MODE)  # the umask took bits away
    except BaseException:
        os.close(lock)
        raise
    return lock


class _Place:
    """A thread's place in the queue of its process."""

    def __init__(self, thread: int) -> None:
        self.thread = thread
        self.given = threading.Event()


class WriteQueue:
    """The queue in this process, and its place among the other processes.

    Args:
        path: The lock files' common path; `-gate` and `-turn` follow.
        name: The databases, named in `DatabaseBusyError`.
    """

    def __init__(self, path: Path, name: str) -> None:
        self._name = name
        self._gate = lock_file(path.with_name(f"{path.name}-gate"))
        self._turn = lock_file(path.with_name(f"{path.name}-turn"))
        self._changed = threading.Condition()
        self._waiting: deque[_Place] = deque()
        self._holder: int | None = None  # the thread that has the turn
        self._depth = 0
        self._fetching = False
        self._fetcher: threading.Thread | None = None

    @contextmanager
    def turn(self, limit: float | None = None) -> Iterator[None]:
        """Has the turn while the block runs; inside a block of the same thread at once.

        Args:
            limit: The seconds to wait; `None` for this process's `patience`.

        Raises:
            DatabaseBusyError: The turn did not come in time.
        """
        self.enter(limit)
        try:
            yield
        finally:
            self.leave()

    def enter(self, limit: float | None = None) -> None:
        """Waits for the turn; `leave` gives it back, in the same thread.

        Raises:
            DatabaseBusyError: The turn did not come in time.
        """
        me = threading.get_ident()
        with self._changed:
            if self._holder == me:
                self._depth += 1
                return
            free = self._holder is None and not self._waiting and not self._fetching
            if free and self._taken_at_once():
                self._holder, self._depth = me, 1
                return
            place = _Place(me)
            self._waiting.append(place)
            self._start_fetcher()
            self._changed.notify_all()
        try:
            given = place.given.wait(patience() if limit is None else limit)
        except BaseException:
            if self._withdraw(place):
                self.leave()
            raise
        if not given and not self._withdraw(place):
            raise DatabaseBusyError("database_busy", file=self._name, tries=1)

    def leave(self) -> None:
        """Gives the turn back, once for every `enter`."""
        with self._changed:
            if self._holder != threading.get_ident():
                raise RuntimeError("this thread does not have the turn")
            self._depth -= 1
            if self._depth == 0:
                self._holder = None
                fcntl.flock(self._turn, fcntl.LOCK_UN)
                self._changed.notify_all()

    def _withdraw(self, place: _Place) -> bool:
        """Takes a thread out of the queue; `True` when it was given the turn meanwhile."""
        with self._changed:
            if place.given.is_set():
                return True
            self._waiting.remove(place)
            return False

    def _taken_at_once(self) -> bool:
        """Takes a turn nobody has and nobody waits for, in any process."""
        try:
            fcntl.flock(self._gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        try:
            fcntl.flock(self._turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        finally:
            fcntl.flock(self._gate, fcntl.LOCK_UN)
        return True

    def _start_fetcher(self) -> None:
        """Starts the fetcher at the first wait; it stays for the life of the process."""
        if self._fetcher is None or not self._fetcher.is_alive():
            self._fetcher = threading.Thread(  # no database: it only waits for the lock
                target=self._fetch, name="write-queue", daemon=True
            )
            self._fetcher.start()

    def _fetch(self) -> None:
        """Waits for the kernel's lock whenever a thread waits, and hands the turn over."""
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._waiting and self._holder is None)
                self._fetching = True
            fcntl.flock(self._gate, fcntl.LOCK_EX)
            fcntl.flock(self._turn, fcntl.LOCK_EX)
            fcntl.flock(self._gate, fcntl.LOCK_UN)
            with self._changed:
                self._fetching = False
                if not self._waiting:  # the last one gave up meanwhile
                    fcntl.flock(self._turn, fcntl.LOCK_UN)
                    continue
                place = self._waiting.popleft()
                self._holder, self._depth = place.thread, 1
                place.given.set()


_lock = threading.Lock()
# The queues of this process, by their lock files' path; they stay until it ends.
_queues: dict[Path, WriteQueue] = {}


def queue_at(path: Path, name: str) -> WriteQueue:
    """This process's one queue with these lock files.

    Raises:
        OSError: The lock files cannot be made.
    """
    with _lock:
        found = _queues.get(path)
        if found is None:
            found = _queues[path] = WriteQueue(path, name)
        return found
