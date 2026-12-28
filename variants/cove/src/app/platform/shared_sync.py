"""One write to the disk for the commits of several threads, and what follows a failure (DAT-14).

SQLite's `synchronous = FULL` waits for the disk in every commit, one after the other. A transaction
of the ORM (platform/sqlite_backend/base.py) commits with `NORMAL` instead, gives its turn to the
next writer, and only then waits here until its log is on the disk. One thread waits for the disk
(`fdatasync`) on behalf of all that committed before it began. Nothing that follows a commit runs
earlier: no answer goes out, and no hook of `on_commit` runs.

Linux reports a write that failed once to each open file, and takes the next sync as good. So:

- The log is opened before the transaction writes, and stays open: a file opened afterward would
  miss a failure SQLite's own checkpoint met first.
- After a failure no sync proves anything any more. The database is marked for every process of the
  container: each change is refused at once (`refuse_marked`), reading goes on. The marker is a file
  in memory, made before the first commit, so that marking needs no room.
- `database_engine.repair` has SQLite write everything the program sees into the database file anew
  and wait for the disk, then checks the file. Only when both went well the mark goes. A new
  container has no mark: its first connection reads the log by its checksums and leaves out what
  never reached the disk.
"""

import logging
import os
import threading
from pathlib import Path

from app.kernel.events import Event
from app.platform.database_transactions import DatabaseError
from app.platform.write_queue import lock_file

logger = logging.getLogger(__name__)

type _Identity = tuple[int, int, int]


class DatabaseDiskError(DatabaseError):
    """The disk failed to keep a change, or did so before and the database is not repaired yet."""


class SharedSync:
    """The log of one database, open in this process, and who waits for it.

    Args:
        database: The database file; its log lies beside it.
        marker: The file whose size marks the database for every process.

    Raises:
        OSError: There is no log yet, or one of the files cannot be opened.
    """

    def __init__(self, database: Path, marker: Path) -> None:
        self._files: list[int] = []
        self._database = database
        self._marker = lock_file(marker)
        self._files.append(self._marker)
        self.identity = identity(database, marker)
        self._log = os.open(_log(database), os.O_RDONLY | os.O_CLOEXEC)
        self._files.append(self._log)
        self._changed = threading.Condition()
        self._committed = 0
        self._kept = 0
        self._syncing = False
        self._failure: OSError | None = None

    def __del__(self) -> None:
        """Closes the files once no thread waits any more."""
        for file in self._files:
            os.close(file)

    @property
    def failed(self) -> bool:
        """Whether a sync of this log failed: it is never used again."""
        return self._failure is not None

    def committed(self) -> int:
        """Notes a commit, before its writer gives the turn away; returns its number."""
        with self._changed:
            self._committed += 1
            return self._committed

    def wait(self, number: int) -> None:
        """Waits until a commit is on the disk.

        Raises:
            DatabaseDiskError: The disk failed; whether the change is kept is unknown.
        """
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._over(number) or not self._syncing)
                if self._kept >= number:
                    return
                if self._failure is not None:
                    raise _disk_error(self._database) from self._failure
                self._syncing, upto = True, self._committed
            self._sync(upto)

    def _over(self, number: int) -> bool:
        return self._kept >= number or self._failure is not None

    def _sync(self, upto: int) -> None:
        """Waits for the disk for every commit up to `upto`; a failure marks the database first."""
        kept, failure = self._kept, None
        try:
            os.fdatasync(self._log)
            kept = upto
        except OSError as error:
            failure = error
            first = os.fstat(self._marker).st_size == 0
            os.ftruncate(self._marker, 1)
        finally:  # an interrupted sync proves nothing: the next thread waits for the disk again
            with self._changed:
                self._syncing, self._kept, self._failure = False, kept, failure
                self._changed.notify_all()
        if failure is not None and first:
            extra = {"file": self._database.name, "detail": failure.strerror}
            logger.error(Event.DATABASE_DISK_FAILED, extra=extra)


_lock = threading.Lock()
# The open logs of this process, one for each database.
_logs: dict[Path, SharedSync] = {}


def of(database: Path, marker: Path) -> SharedSync | None:
    """The log a transaction that begins now shares; `None` while the database has none yet.

    A restored database has another log, and after `repair` every failure from before is settled:
    both get a log opened anew.
    """
    try:
        with _lock:
            found = _logs.get(database)
            if found is None or found.failed or found.identity != identity(database, marker):
                _let_go()
                found = _logs[database] = SharedSync(database, marker)
            return found
    except OSError:
        return None


def _let_go() -> None:
    """Closes the logs SQLite deleted: an open one keeps its room on the disk."""
    for database in [database for database in _logs if not _log(database).exists()]:
        del _logs[database]


def identity(database: Path, marker: Path) -> _Identity:
    """Tells the log now in place from another one, and from itself before a repair.

    Raises:
        OSError: One of the files is not there.
    """
    log = _log(database).stat()
    return log.st_dev, log.st_ino, marker.stat().st_mtime_ns


def is_marked(marker: Path) -> bool:
    """Whether a sync of the database failed and it is not repaired yet."""
    try:
        return marker.stat().st_size > 0
    except FileNotFoundError:
        return False


def refuse_marked(database: Path, marker: Path) -> None:
    """Refuses a change while the database is marked.

    Raises:
        DatabaseDiskError: It is.
    """
    if is_marked(marker):
        raise _disk_error(database)


def clear(marker: Path) -> None:
    """Takes the mark away: the file in place holds everything, or it is another one."""
    if is_marked(marker):
        os.truncate(marker, 0)


def _log(database: Path) -> Path:
    return database.with_name(f"{database.name}-wal")


def _disk_error(database: Path) -> DatabaseDiskError:
    return DatabaseDiskError("database_disk_failed", file=str(database))
