"""Django's SQLite backend with the program's rules (DAT-11, DAT-14, LOG-13).

- Every database the program writes is opened as platform/database_engine.py says: in WAL mode,
  `synchronous=FULL`, foreign keys, temporary tables in memory, a small page cache of fixed size
  and no memory map.
- Every `atomic()` first waits for its turn in the one queue of everyone who writes
  (platform/write_queue.py), then starts with `BEGIN IMMEDIATE`: it never loses against another
  writer in the middle. It gives the turn back after the commit or the rollback. A statement
  outside a transaction that may write waits for its turn as well; one that only reads never does.
- The reference database, which the program only reads, has a memory map of 256 MiB, its pages
  shared by every process.
- No `AUTOINCREMENT`: a key still grows with each insert, and what removes old rows never removes
  the newest one, so that no ID comes back.
- A connection stays open for its thread (`CONN_MAX_AGE=None`), so that SQLite's cache stays warm;
  each thread closes its own when it ends (kernel/threads.py).
- Identity guard: a restore replaces the database file. A connection remembers the device and
  inode of the file it opened; before it is used outside a transaction, and in
  `close_if_unusable_or_obsolete()`, a different file closes it, and the next use connects to the
  new one. Before the switch, the restore closes the idle connection of every thread of its
  process (`release_everywhere`), since the switch waits until no connection holds the file.
  While the file is missing, for the moment of the switch, the connection stays; a file this
  process opened once is never created anew (`mode=rw`), and a new one is never made next to the
  log of an earlier one (`database_engine.check_beside`).
- Write transactions are counted for `/metrics` as `sqlite_commit`, from the wait for the turn to
  the commit, unless the block runs `unmeasured()` (LOG-13). None is run again as long as every
  writer stands in the queue; one that finds the file locked by a foreign program is, and counts
  as `sqlite_retry`.

`OPTIONS` takes `waits`, the process's `Meter` (`None` counts nothing); `read_only` for a
database the program only reads, such as the reference database: `mode=ro` and `immutable=1`,
without the pragmas that write; and `plain` for one a build writes alone, the new reference
database: without the queue.
"""

import os
import re
import sqlite3
import time
import weakref
from collections.abc import Callable
from pathlib import Path

# Any (QUA-02): Django's database backend passes on any arguments and parameters.
from typing import Any

from django.db.backends.sqlite3 import base

from app.platform import database_engine
from app.platform.database import read_only_uri, run_again, shared_file
from app.platform.database_engine import WRITING, check_beside, uri
from app.platform.meter import Meter, labels, measured
from app.platform.write_queue import WriteQueue

# The pragmas of every connection.
EVERY = ("PRAGMA temp_store = MEMORY",)
# Of a database the program reads only.
READING = ("PRAGMA mmap_size = 268435456",)
# How long a connection waits for a lock of SQLite, such as a foreign program's, before it fails.
BUSY_TIMEOUT_SECONDS = 30.0
# The first word of the statements that never write, or that begin or end a transaction.
_NO_WRITE = re.compile(
    r"\s*(?:SELECT|VALUES|EXPLAIN|PRAGMA|BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b",
    re.IGNORECASE,
)
# The database files this process has opened; they are never created anew.
_OPENED: set[str] = set()
# Every connection wrapper of this process, in any thread, for `release_everywhere`.
_WRAPPERS: weakref.WeakSet[DatabaseWrapper] = weakref.WeakSet()
# The identity a released connection gets: no file has it, so the guard connects anew.
_RELEASED: tuple[int, int] = (-1, -1)

type Identity = tuple[int, int] | None
"""Device and inode of a database file; `None` when it cannot be read."""


def forget(path: Path) -> None:
    """Lets this process create the file anew, for the migration after a restore (BAK-04).

    A backup made before the first start holds no database.
    """
    _OPENED.discard(str(path))


def release_everywhere() -> int:
    """Closes the connection of every wrapper of this process outside a transaction (BAK-04).

    For the switch of a restore: the threads they belong to rest meanwhile (maintenance), and
    each connects anew at its next use, as its identity no longer fits any file. One inside a
    transaction is left alone; the switch tries again until it ended.

    Returns:
        How many connections stay open, those inside a transaction.
    """
    left = 0
    for wrapper in list(_WRAPPERS):
        raw = wrapper.connection
        if raw is None or wrapper.plain:
            continue
        if wrapper.in_atomic_block:
            left += 1
            continue
        wrapper._identity = _RELEASED
        raw.close()
    return left


def pragmas(*, writing: bool) -> tuple[str, ...]:
    """The pragmas of a new connection; `writing` for a database the program writes."""
    return (*WRITING, *EVERY) if writing else (*EVERY, *READING)


def _keeping(
    kind: type[sqlite3.Connection], opened: list[sqlite3.Connection]
) -> Callable[..., sqlite3.Connection]:
    """`sqlite3.connect`'s factory: the connection, also kept in `opened`, to close on an error."""

    def factory(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = kind(*args, **kwargs)
        opened.append(connection)
        return connection

    return factory


def identity(path: Path) -> Identity:
    """The device and inode of the file; `None` when it is missing."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino


class Cursor(base.SQLiteCursorWrapper):
    """Django's cursor; a statement outside a transaction that may write waits for its turn.

    Only `execute`: `executemany` commits row by row outside a transaction, and Django runs it
    inside `atomic()`.
    """

    wrapper: DatabaseWrapper

    def execute(self, query: str, params: Any = None) -> Any:
        """Runs the statement; alone, it is run again should a foreign program hold the file.

        What an `INSERT ... RETURNING` gives back is read after the turn: SQLite then commits a
        moment later, and the next writer waits for it at its `BEGIN IMMEDIATE`.
        """
        wrapper = self.wrapper
        if self.connection.in_transaction or wrapper.plain:
            return super().execute(query, params)
        statement = super().execute
        if _NO_WRITE.match(query):
            return run_again(
                lambda: statement(query, params), wrapper.file, retried=wrapper.retried
            )
        with database_engine.turn(wrapper.file):
            return run_again(
                lambda: statement(query, params), wrapper.file, retried=wrapper.retried
            )


class DatabaseWrapper(base.DatabaseWrapper):
    """One thread's connection to one of the program's databases."""

    # No AUTOINCREMENT (module docstring).
    data_types_suffix: dict[str, str] = {}  # noqa: RUF012 - Django's own class attribute

    _waits: Meter | None = None
    _identity: Identity = None
    _read_only = False
    plain = False
    _begun: float | None = None
    # The queue this connection has its turn in, while a transaction is open.
    _turn: WriteQueue | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _WRAPPERS.add(self)

    @property
    def file(self) -> Path:
        """The database file."""
        return Path(self.settings_dict["NAME"])

    def get_connection_params(self) -> dict[str, Any]:
        """Django's parameters, with the program's options and timeout."""
        params: dict[str, Any] = super().get_connection_params()
        self._waits = params.pop("waits", None)
        self._read_only = bool(params.pop("read_only", False))
        self.plain = self._read_only or bool(params.pop("plain", False))
        params.setdefault("timeout", BUSY_TIMEOUT_SECONDS)
        return params

    def get_new_connection(self, conn_params: dict[str, Any]) -> Any:
        """Opens the file with the program's pragmas and remembers which file it is."""
        path = self.file
        if self._read_only:
            conn_params = {**conn_params, "database": read_only_uri(path)}
        if self.plain:
            return self._prepared(path, conn_params, sqlite3.Connection)
        database_engine.load()
        with database_engine.opening(path):  # until its identity is known, the file stays (BAK-04)
            if str(path) not in _OPENED:
                path.parent.mkdir(parents=True, exist_ok=True)
                check_beside(path)
                shared_file(path)  # any user ID of group 0 writes it (CTR-13)
            name = uri(path, created=str(path) in _OPENED)
            lock = database_engine.used(path)
            try:
                connection = self._prepared(
                    path, {**conn_params, "database": name}, database_engine.Connection
                )
            except BaseException:
                os.close(lock)
                raise
            connection.use(lock)
            return connection

    def _prepared(
        self, path: Path, conn_params: dict[str, Any], kind: type[sqlite3.Connection]
    ) -> Any:
        """The connection with the program's pragmas; closed again when one of them fails."""
        opened: list[sqlite3.Connection] = []
        try:
            connection: sqlite3.Connection = super().get_new_connection(
                {**conn_params, "factory": _keeping(kind, opened)}
            )
            if not self.plain:
                _OPENED.add(str(path))
            for pragma in pragmas(writing=not self.plain):
                connection.execute(pragma)
        except BaseException:
            # Django's own pragmas fail on a file that is no database, and leave it open.
            for unfinished in opened:
                unfinished.close()
            raise
        self._identity = identity(path)
        return connection

    def create_cursor(self, name: str | None = None) -> Any:  # noqa: ARG002 - Django's signature
        """Django's cursor, which waits for its turn before it writes alone (`Cursor`)."""
        cursor = self.connection.cursor(factory=Cursor)
        cursor.wrapper = self
        return cursor

    def ensure_connection(self) -> None:
        """Connects anew when the file was replaced since; never inside a transaction."""
        if self.connection is not None and not self.in_atomic_block and self._replaced():
            self.close()
        super().ensure_connection()

    def close_if_unusable_or_obsolete(self) -> None:
        """The identity guard between two units of work, and Django's own checks."""
        if self.connection is not None and not self.in_atomic_block and self._replaced():
            self.close()
            return
        super().close_if_unusable_or_obsolete()

    def _replaced(self) -> bool:
        """Whether another file is in place now; a missing one is not there yet."""
        current = identity(self.file)
        return current is not None and current != self._identity

    def _start_transaction_under_autocommit(self) -> None:
        """Waits for the turn, then `BEGIN IMMEDIATE`; the time to the commit is counted (LOG-13).

        Raises:
            DatabaseBusyError: The turn did not come in time.
        """
        self._begun = time.monotonic() if measured() else None
        if self.plain:
            super()._start_transaction_under_autocommit()  # type: ignore[misc]  # not in the stubs
            return
        queue = database_engine.queue(self.file)
        queue.enter()
        self._turn = queue
        try:
            self.cursor().execute("BEGIN IMMEDIATE")
        except BaseException:
            self._give_back()
            raise

    def _give_back(self) -> None:
        """Gives the turn back once the transaction is over."""
        queue, self._turn = self._turn, None
        if queue is not None:
            queue.leave()

    def _commit(self) -> None:
        """Commits; a commit that went through is counted with its time since the wait began.

        A commit that fails leaves the transaction open: Django rolls it back, and only then the
        next writer has its turn.
        """
        super()._commit()  # type: ignore[misc]  # not in the stubs
        self._give_back()
        begun, self._begun = self._begun, None
        if begun is not None:
            self._count("sqlite_commit", (time.monotonic() - begun) * 1000)

    def _rollback(self) -> None:
        """Rolls back; nothing is counted."""
        self._begun = None
        try:
            super()._rollback()  # type: ignore[misc]  # not in the stubs
        finally:
            self._give_back()

    def _close(self) -> None:
        """Closes the connection, which ends an open transaction, and gives its turn back."""
        try:
            super()._close()  # type: ignore[misc]  # not in the stubs
        finally:
            self._give_back()

    def retried(self, ms: float) -> None:
        """Counts one lost try of a transaction or statement and what it cost (LOG-13)."""
        if measured():
            self._count("sqlite_retry", ms)

    def _count(self, name: str, ms: float) -> None:
        if self._waits is not None:
            self._waits.add(name, labels(database=self.file.stem), ms)
