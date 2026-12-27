"""SQLite with one writer at a time, for several processes and threads (DAT-11).

Every process opens the program's databases itself, in WAL mode: readers never wait, each sees the
state its transaction began with, and whoever writes stands in one queue with all the others first
(platform/write_queue.py, `turn`). A process that ends in the middle, also after `kill -9`, leaves
nothing behind but SQLite's own log, which the next connection takes over.

SQLite is the one Python brings. A program on an older one than `OLDEST` refuses to start: before
it, a log begun anew by one connection could make another one overwrite pages of the file.

The processes meet in a folder of their group in memory, `SIDECARS`, with the rights of `/config`
(platform/group_folder.py): the lock files of the queue, and two for each database.

- `opening` is held while a process opens the file, together with others; alone by the first one,
  which switches a new or a restored file to WAL: SQLite refuses that to a second one as locked.
- `users` is held, together with others, for as long as a connection is open.

A restore switches the files only while it holds both alone (`exclusive`): then no process, no
other thread of its own either, has the database open, and one that opens it meanwhile waits before
it opens the file, then starts on the new one (BAK-04). SQLite alone would not notice: the last
connection to the old file would remove the log of the new one, which has the same name.

No other code opens the file of a database itself, not even to read its first bytes: the kernel
takes SQLite's locks on a file from a process as soon as it closes any descriptor of that file, and
the next process to close the database would remove a log this one still writes. For a file this
process has opened as a database, `is_database` asks SQLite.
"""

import contextlib
import fcntl
import hashlib
import os
import sqlite3
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

# Any (QUA-02): `sqlite3.connect` hands its arguments to the factory.
from typing import Any

from app.kernel.errors import AdapterError, ConfigError
from app.platform import group_folder
from app.platform.database_transactions import DatabaseError
from app.platform.write_queue import WriteQueue, lock_file, queue_at

# Where the lock files of the databases lie, and the container's mark (platform/database_owner.py).
SIDECARS = Path("/dev/shm/aquarium")  # noqa: S108 - shared memory, a folder of the group
# The first SQLite whose log begun anew is safe with several connections.
OLDEST = (3, 51, 3)
# The page cache of one connection, in KiB: fixed, so that the memory of a process is known.
CACHE_KIB = 2048
# The size SQLite cuts the log back to once its content is in the file.
LOG_BYTES = 16 * 1024 * 1024

# The pragmas of a connection that writes a database of the program.
WRITING = (
    "PRAGMA journal_mode = WAL",
    # Every commit on disk when it returns (DAT-14).
    "PRAGMA synchronous = FULL",
    f"PRAGMA cache_size = -{CACHE_KIB}",
    f"PRAGMA journal_size_limit = {LOG_BYTES}",
)

# The names of SQLite's own files beside a database, after its name and a hyphen; a copy of the
# database holds what is in them.
SIDE_FILES = r"(?:wal|shm|journal)"
_BESIDE = ("-wal", "-journal")
_OPENING = "opening"
_USERS = "users"
_QUEUE = "queue"
_HEADER = b"SQLite format 3\x00"
# How often `exclusive` tries again while a process still closes the database.
_LOOK_SECONDS = 0.05

_lock = threading.Lock()
# Why this process opens no database any more, once `forbid` said so.
_forbidden: list[str] = []
# The databases this process has opened, by their resolved path; no code opens these files itself.
_opened: set[str] = set()


class ForbiddenError(RuntimeError):
    """A process opened a database after it said it never would again: a mistake in the program."""


def forbid(reason: str) -> None:
    """From now on every database this process opens raises `ForbiddenError`.

    `serve` (PID 1) says so once it started: the watcher cannot end it, so it must hold no
    database open when the watcher ends every process that does (CTR-15).
    """
    with _lock:
        _forbidden[:] = [reason]


def allow_again() -> None:
    """Takes `forbid` back; for the tests, which run `serve` in their own process."""
    with _lock:
        _forbidden.clear()


def load() -> str:
    """Makes the folder of the lock files usable for this process, before it opens a database.

    Returns:
        The version of SQLite.

    Raises:
        ConfigError: The folder cannot be used by this process.
        ForbiddenError: This process said it opens no database any more (`forbid`).
    """
    with _lock:
        if _forbidden:
            raise ForbiddenError(f"this process opens no database: {_forbidden[0]}")
    group_folder.require(SIDECARS)
    return sqlite3.sqlite_version


def check(targets: Path) -> None:  # noqa: ARG001 - the same call in every variant
    """Refuses to start on a SQLite that is too old (`OLDEST`).

    Raises:
        ConfigError: SQLite is too old, or the folder of the lock files cannot be used.
    """
    if sqlite3.sqlite_version_info < OLDEST:
        oldest = ".".join(str(part) for part in OLDEST)
        raise ConfigError("sqlite_too_old", found=sqlite3.sqlite_version, oldest=oldest)
    load()


def sidecar(database: Path, suffix: str, folder: Path = SIDECARS) -> Path:
    """The path of a lock file of a database, by the file symbolic links lead to."""
    digest = hashlib.sha256(os.path.realpath(database).encode()).hexdigest()[:16]
    return folder / f"db-{digest}-{suffix}"


def made(database: Path) -> bool:
    """Whether the database is there; an empty file is one a process is making just now."""
    with contextlib.suppress(OSError):
        return database.stat().st_size > 0
    return False


def is_database(path: Path) -> bool:
    """Whether a file is a SQLite database, whatever it is called.

    The header is read only of a file this process has never opened as a database (see above).

    Raises:
        OSError: The file is missing or cannot be read.
    """
    with _lock:  # nobody opens it as a database meanwhile (`used`)
        if os.path.realpath(path) not in _opened:
            with path.open("rb") as file:
                return file.read(len(_HEADER)) == _HEADER
    if not path.stat().st_size:
        return False
    with opening(path):
        name = uri(path, created=True)
        with contextlib.closing(sqlite3.connect(name, uri=True)) as probe:
            try:
                probe.execute("PRAGMA schema_version").fetchone()
            except sqlite3.DatabaseError as error:
                return error.sqlite_errorcode != sqlite3.SQLITE_NOTADB
    return True


class Connection(sqlite3.Connection):
    """A connection that holds the database's `users` lock until it is closed."""

    def __init__(self, database: str, *args: Any, **kwargs: Any) -> None:
        super().__init__(database, *args, **kwargs)
        self._leave: Callable[[], object] = lambda: None

    def use(self, lock: int) -> None:
        """Takes over the lock; one that is forgotten open gives it back when it goes."""
        self._leave = weakref.finalize(self, os.close, lock)

    def close(self) -> None:
        """Closes the connection, then gives the lock back."""
        super().close()
        self._leave()


def used(database: Path, folder: Path = SIDECARS) -> int:
    """Takes the `users` lock of a database that is about to be opened; the caller closes it.

    Within `opening`, so that nobody holds it alone.

    Raises:
        sqlite3.OperationalError: The lock cannot be taken, and so the database not opened.
    """
    path = sidecar(database, _USERS, folder)
    with _lock:
        _opened.add(os.path.realpath(database))
    with _as_sqlite(path):
        lock = lock_file(path)
        try:
            fcntl.flock(lock, fcntl.LOCK_SH)
        except BaseException:
            os.close(lock)
            raise
        return lock


def uri(path: Path, *, created: bool) -> str:
    """The URI that opens a database of the program.

    Args:
        path: The database file.
        created: The file was opened before; it is never created anew (`mode=rw`): a restore
            switches the files, and an empty database beside the restored one would spoil it.
    """
    return path.as_uri() + ("?mode=rw" if created else "?mode=rwc")


def connect(
    database: Path, *, created: bool, timeout: float, autocommit: bool = False
) -> Connection:
    """Opens a database; the caller holds it in its place (`opening`).

    Args:
        database: The database file.
        created: The file was opened before and is never created anew (`uri`).
        timeout: The seconds a statement waits for a lock of SQLite.
        autocommit: Every statement alone; otherwise as Python did before `autocommit` came.

    Raises:
        sqlite3.Error: SQLite cannot open it.
    """
    name = uri(database, created=created)
    lock = used(database)
    try:
        if autocommit:
            connection = sqlite3.connect(
                name, uri=True, timeout=timeout, autocommit=True, factory=Connection
            )
        else:
            connection = sqlite3.connect(name, uri=True, timeout=timeout, factory=Connection)
    except BaseException:
        os.close(lock)
        raise
    connection.use(lock)
    try:
        connection.execute(WRITING[0])  # the first one alone, in `opening`
    except BaseException:
        connection.close()
        raise
    return connection


def prepare(connection: sqlite3.Connection) -> None:
    """Gives a new connection the pragmas of one that writes a database of the program."""
    for pragma in WRITING:
        connection.execute(pragma)


def queue(database: Path) -> WriteQueue:
    """The queue of everyone who writes the databases beside this one, it included.

    Raises:
        sqlite3.OperationalError: Its lock files cannot be made.
    """
    path = sidecar(database.parent, _QUEUE)
    with _as_sqlite(path):
        return queue_at(path, database.name)


@contextlib.contextmanager
def turn(database: Path) -> Iterator[str]:
    """Has the turn to write while the block runs, with the statement that begins a transaction.

    Raises:
        DatabaseBusyError: The turn did not come in time (platform/write_queue.py).
    """
    with queue(database).turn():
        yield "BEGIN IMMEDIATE"


def check_beside(path: Path) -> None:
    """Refuses to create a database next to SQLite's files of an earlier one.

    A log that a killed process left holds commits; for a missing file they belong to a database
    that is gone, and a new file with them would be spoilt.

    Raises:
        DatabaseError: The file is missing and such files are there.
    """
    if path.exists():
        return
    stray = [path.name + ending for ending in _BESIDE if Path(f"{path}{ending}").exists()]
    if stray:
        raise DatabaseError("database_stray_files", file=str(path), files=", ".join(stray))


@contextlib.contextmanager
def opening(database: Path, folder: Path = SIDECARS) -> Iterator[None]:
    """Keeps the database's file in its place while the block opens it (BAK-04, DAT-11).

    Every connection is opened in such a block. It waits while `exclusive` holds the database
    closed. A file nobody opened yet, a new or a restored one, is opened by one process alone. The
    size of the lock file says whether one did since the container started: one byte, or none.

    Args:
        database: The database file, also one that is not there yet.
        folder: The folder of the lock files, which `load` has made.

    Raises:
        sqlite3.OperationalError: The lock cannot be taken, and so the database not opened.
    """
    path = sidecar(database, _OPENING, folder)
    with contextlib.ExitStack() as held:
        with _as_sqlite(path):
            lock = lock_file(path)
            held.callback(os.close, lock)
            fcntl.flock(lock, fcntl.LOCK_SH)
            first = not made(database) or os.fstat(lock).st_size == 0
            if first:
                fcntl.flock(lock, fcntl.LOCK_EX)
        yield
        if first:
            os.ftruncate(lock, 1)


@contextlib.contextmanager
def _as_sqlite(path: Path) -> Iterator[None]:
    """An error of a lock file becomes SQLite's own: the database cannot be opened."""
    try:
        yield
    except OSError as error:
        raise sqlite3.OperationalError(f"unable to open {path}: {error.strerror}") from error


@contextlib.contextmanager
def exclusive(
    databases: Sequence[Path],
    *,
    wait: float,
    folder: Path = SIDECARS,
    again: Callable[[], object] = lambda: None,
) -> Iterator[None]:
    """Holds every database closed for all processes while the block runs (BAK-04).

    Takes the two lock files of each database alone. The caller closes its own connections first:
    one left open, in any thread, holds the lock.

    All the locks are taken at once, and between two tries none is held: a process that still
    works with one of the databases may need another connection, to any of them, to come to its
    end. So processes that open them again and again can use up `wait`; the maintenance mode keeps
    them away.

    Args:
        databases: The database files.
        wait: How long to wait for processes that are still closing.
        folder: The folder of the lock files.
        again: Runs before each further try, such as closing this process's connections once
            their transactions ended.

    Raises:
        ConfigError: The folder of the lock files cannot be made or used by this process.
        AdapterError: A database is still open after `wait` (`database_in_use`), or a lock cannot
            be taken (`lock_failed`).
    """
    group_folder.require(folder)
    # In one order for every caller: of two at the same time, one gets the first lock and goes on.
    ordered = sorted(databases, key=os.path.realpath)
    deadline = time.monotonic() + wait
    with contextlib.ExitStack() as held:
        while (open_still := _lock_all(ordered, folder, held)) is not None:
            held.close()
            if time.monotonic() >= deadline:
                raise AdapterError("database_in_use", file=str(open_still))
            time.sleep(_LOOK_SECONDS)
            again()
        try:
            yield
        finally:
            for database in ordered:  # the next one to open the file now in place does it alone
                os.truncate(sidecar(database, _OPENING, folder), 0)


def _lock_all(
    databases: Sequence[Path], folder: Path, held: contextlib.ExitStack[bool | None]
) -> Path | None:
    """Locks the databases until `held` ends, up to the first one a process opens or has open.

    Returns:
        That database, `None` when every one is locked.
    """
    for database in databases:
        for suffix in (_OPENING, _USERS):
            path = sidecar(database, suffix, folder)
            try:
                lock = lock_file(path)
                held.callback(os.close, lock)
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return database
            except OSError as error:
                raise AdapterError("lock_failed", file=str(path), detail=error.strerror) from error
    return None
