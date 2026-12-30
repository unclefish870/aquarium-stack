"""The tries of a transaction, and SQLite's errors told apart (DAT-11).

Kept apart from platform/database.py, so that the database engine beside it (`database_engine`,
the part each variant has for itself) can use these errors too.
"""

import random
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from types import TracebackType

from app.kernel.errors import AdapterError

# How long a transaction that lost a conflict is run again before it gives up (DAT-11).
RETRY_SECONDS = 5.0
# The wait before the next try grows by this much with each try, up to `_WAIT_STEPS` of them.
_WAIT_STEP_SECONDS = 0.0002
_WAIT_STEPS = 8
# SQLite's primary result code for a busy database; `SQLITE_BUSY_SNAPSHOT` is 517, also 5 below.
_SQLITE_BUSY = 5
# SQLite's primary result codes that refuse one record, not the database (`of_the_record`):
# too big, a constraint, a type mismatch, a parameter out of range.
_OF_THE_RECORD = frozenset({18, 19, 20, 25})
# How many errors back `is_busy` looks for SQLite's own.
_CHAIN = 8


class DatabaseError(AdapterError):
    """SQLite failed: a damaged file, a full disk, a locked database (ARC-09)."""


class DatabaseBusyError(DatabaseError):
    """A transaction lost against other writers until its time to try or to wait passed."""


class LostTurn(BaseException):
    """A call that read first may not write; it comes again (platform/once_run.py).

    Someone else committed since, or its turn did not come in time.

    No `Exception`, so that nothing between the statement and `run_once` answers or logs it.
    """


def is_busy(error: BaseException) -> bool:
    """Whether an error, or one it was raised from, is SQLite's `SQLITE_BUSY` of any kind.

    A transaction that failed so changed nothing and may be run again whole; one that gave up
    waiting for its turn never began, and has no error of SQLite behind it.
    """
    seen: BaseException | None = error
    for _ in range(_CHAIN):
        if seen is None:
            break
        if isinstance(seen, DatabaseBusyError):
            return True
        code = getattr(seen, "sqlite_errorcode", None)
        if isinstance(seen, sqlite3.Error) and isinstance(code, int):
            return code & 0xFF == _SQLITE_BUSY
        # Django's errors name SQLite's as their cause; its sessions raise one while handling it.
        seen = seen.__cause__ or seen.__context__
    return False


def of_the_record(error: BaseException) -> bool:
    """Whether the database refused only this record, not every write.

    A constraint it breaks, a value too large or of the wrong type: the same record is refused
    every time, while the next one goes in. A busy, locked, read-only, full or damaged database
    refuses every record alike, and the same record goes in once it takes writes again. Whoever
    keeps refused records to write them again keeps only these, so that one bad record never
    stops the ones behind it.
    """
    seen: BaseException | None = error
    for _ in range(_CHAIN):
        if seen is None:
            break
        code = getattr(seen, "sqlite_errorcode", None)
        if isinstance(seen, sqlite3.Error) and isinstance(code, int):
            return code & 0xFF in _OF_THE_RECORD
        if isinstance(seen, sqlite3.IntegrityError | sqlite3.DataError):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


class Attempt[T]:
    """One try of a transaction: a context around it that keeps a conflict instead of raising it.

    Args:
        opened: Starts the transaction; its context commits at the end of the block.
        again: Whether a conflict may be kept for another try; `False` inside a transaction
            that is already open, whose own outermost try runs everything again.
    """

    def __init__(self, opened: Callable[[], AbstractContextManager[T]], *, again: bool) -> None:
        self._opened = opened
        self._again = again
        self._context: AbstractContextManager[T] | None = None
        self.conflict: BaseException | None = None

    @property
    def committed(self) -> bool:
        """Whether the try committed; read after its `with`, never return inside it.

        A `return` (or `break`, `yield`) inside the `with` ends the block normally: the commit runs
        in `__exit__`, and a commit that lost is kept as `conflict`, which Python cannot turn into
        an error of the `return`. The caller would get the value of a rolled-back try, and the loop
        would never run again. A structural test keeps every such block free of them.
        """
        return self.conflict is None

    def __enter__(self) -> T:
        """Starts the transaction."""
        self._context = self._opened()
        return self._context.__enter__()

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        """Commits, or rolls back; a conflict is kept for the next try."""
        if self._context is None:  # pragma: no cover - `with` entered it
            return False
        try:
            suppressed = bool(self._context.__exit__(kind, error, traceback))
        except Exception as raised:  # the commit itself lost
            if self._again and is_busy(raised):
                self.conflict = raised
                return True
            raise
        if error is not None and not suppressed and self._again and is_busy(error):
            self.conflict = error
            return True
        return suppressed


def attempts[T](  # noqa: PLR0913 - one per part a caller decides
    opened: Callable[[], AbstractContextManager[T]],
    file: Path,
    *,
    again: bool = True,
    retried: Callable[[float], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[Attempt[T]]:
    """The tries of one transaction, until one commits (DAT-11).

    Used as `for attempt in attempts(...): with attempt as connection: ...`; the body of the
    `with` is the whole transaction and runs again after a conflict. What it does besides the
    database, such as writing a file or sending a mail, belongs after the loop, or it would
    happen once per try.

    Args:
        opened: Starts the transaction; its context commits at the end of the block.
        file: The database, named in `DatabaseBusyError`.
        again: Whether a conflict is tried again here; `False` inside an open transaction.
        retried: Told the milliseconds each lost try cost, for `/metrics` (LOG-13).
        clock: The clock of the limit.
        sleep: Waits between two tries.

    Raises:
        DatabaseBusyError: The transaction lost for `RETRY_SECONDS`.
    """
    started = clock()
    tries = 0
    while True:
        begun = clock()
        attempt = Attempt(opened, again=again)
        yield attempt
        if attempt.conflict is None:
            return
        tries += 1
        if retried is not None:
            retried((clock() - begun) * 1000)
        if clock() - started >= RETRY_SECONDS:
            raise DatabaseBusyError(
                "database_busy", file=str(file), tries=tries
            ) from attempt.conflict
        sleep(random.random() * min(tries, _WAIT_STEPS) * _WAIT_STEP_SECONDS)  # noqa: S311 - a random wait, no secret


def run_again[T](
    statement: Callable[[], T],
    file: Path,
    *,
    retried: Callable[[float], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Runs one statement outside a transaction until it commits (DAT-11).

    Outside a transaction a statement is a transaction of its own: one that lost changed
    nothing and is run again whole, as `attempts` does with a transaction.

    Raises:
        DatabaseBusyError: The statement lost for `RETRY_SECONDS`.
    """
    for attempt in attempts(_nothing, file, retried=retried, clock=clock, sleep=sleep):
        with attempt:
            result = statement()
        if attempt.committed:
            return result
    raise AssertionError  # pragma: no cover - `attempts` ends in a return or an error


@contextmanager
def _nothing() -> Iterator[None]:
    yield
