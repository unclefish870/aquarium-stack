"""One call that may change data, run once with its answer in its commit (DAT-11).

The web's requests (entrypoints/web/once.py), the tool calls of MCP over the network
(entrypoints/mcp/once.py) and the commands of the command line come with a request ID, and come
again with the same ID when they brought no answer. Each such call runs here as one transaction
over both databases (DAT-03):

- An answer stored under its ID: the call ran and committed before; it gets that answer and runs
  no more.
- Otherwise it runs. Its answer is stored in the same commit as its change
  (platform/request_ids.py), in its main database: the program database when it wrote there, else
  the core database. What it writes into the core database besides a change of the program
  database follows the commit (platform/once.py).
- A failed answer (`Shape.failed`) rolls everything back and stores nothing: the call may come
  again. What stays either way (`once.after_end`, such as the audit entry of a failed call) is
  written after the rollback, as after a commit or an error.

Everyone who writes stands in one queue (platform/write_queue.py). A call reads first and takes its
turn at its first write, so that nobody waits for a slow one that only reads yet. Had someone else
committed since it began, what it read may be old: SQLite refuses that write (`LostTurn`),
everything rolls back and `LostCommit` says that the call is to come again. Then it has its turn
from the beginning (`_held`), as has a call without an ID, and loses no more. What a call changed
besides the databases is taken back too (platform/lost_tries.py).

A call that waits for someone outside the program, such as a webhook's target (`apart`), must not
come again: what it did there is done. It runs without a transaction around it, one at a time for
each ID, and its answer is stored at once when it is back.

Writing both databases in one call is an error of the program: the second commit could fail after
the first. From a Git checkout (the dev container and the tests) it raises `TwoDatabasesError`, in
the image it is logged and both commits go ahead, the program database first.

Django is imported inside the functions, once it is set up in this process.
"""

import logging
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from cachetools import TTLCache

from app.kernel.events import Event
from app.platform import database_engine, lost_tries, once, request_ids
from app.platform.database import DatabaseError, LostTurn, is_busy
from app.platform.orm import translated
from app.platform.request_ids import Answer
from app.platform.routers import CORE, PROGRAM

if TYPE_CHECKING:
    from app.platform.sqlite_backend.base import DatabaseWrapper

logger = logging.getLogger(__name__)

# The statements that write, with their table; Django's savepoints and the reads do not count.
_TABLE = re.compile(
    r'\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE|DELETE\s+FROM)\s+"?(\w+)"?',
    re.IGNORECASE,
)
# How long, and how many, calls that lost are remembered: the next try comes at once.
_HELD_SECONDS = 60.0
_HELD_MOST = 1024

_lock = threading.Lock()
# The IDs of the calls that lost and get their turn from the beginning.
_held: TTLCache[int, bool] = TTLCache(maxsize=_HELD_MOST, ttl=_HELD_SECONDS)
_changed = threading.Condition()
# The IDs of the calls that run apart now.
_apart: set[int] = set()


class LostCommit(Exception):  # noqa: N818 - a signal for the caller, no error of the program
    """The commit lost against another writer; everything rolled back, the call is to come again.

    Attributes:
        tables: The tables the call wrote, as `database.table`, for the log.
    """

    def __init__(self, tables: str) -> None:
        super().__init__(tables)
        self.tables = tables


class TwoDatabasesError(RuntimeError):
    """A call wrote the core database and the program database besides its follow-ups."""


@dataclass(frozen=True, slots=True)
class Shape[R]:
    """How a kind of call stores, replays and judges its answers.

    Attributes:
        answer_of: The answer to store, `None` for one that cannot be stored (a stream).
        replayed: The call's result from a stored answer.
        failed: An answer that rolls everything back and stores nothing, such as a 500.
        goes_out: Whether the answer reaches the caller, so that what waits for it runs
            (`once.when_answered`); not a 503, which the steward sends again.
        what: The call for the log, such as `POST /api/v1/…`.
    """

    answer_of: Callable[[R], Answer | None]
    replayed: Callable[[Answer], R]
    failed: Callable[[R], bool]
    goes_out: Callable[[R], bool]
    what: str


def run_once[R](
    key: int | None,
    run: Callable[[], R],
    shape: Shape[R],
    *,
    development: bool,
    apart: bool = False,
) -> R:
    """Runs a call that may change data once, its answer stored with its change.

    Args:
        key: The request ID, `None` for a call without one (it runs the same and stores nothing).
        run: The call.
        shape: How its answers are stored and judged.
        development: Running from a Git checkout: writing both databases raises.
        apart: The call waits for someone outside the program and never runs twice.

    Returns:
        The call's result, or the one replayed from its stored answer.

    Raises:
        LostCommit: The commit lost against another writer; nothing of the call stays.
    """
    with once.scope(key) as current:
        if apart:
            result = _run_apart(key, run, shape, current)
        else:
            result = _run_whole(key, run, shape, current, development=development)
        if shape.goes_out(result):
            once.answer(current)
    return result


def _run_whole[R](
    key: int | None,
    run: Callable[[], R],
    shape: Shape[R],
    current: once.Scope,
    *,
    development: bool,
) -> R:
    """The call as one transaction, with its turn from its first write on or from the beginning."""
    from django.db import transaction  # noqa: PLC0415 - Django is set up here

    changes = lost_tries.Try(_take_turn)
    try:
        with (
            lost_tries.trying(changes),
            _turn_at_first_write(key),
            translated(),
            transaction.atomic(using=CORE),
        ):
            result = _run(key, run, shape, current, development=development)
    except (Exception, LostTurn) as error:
        if not is_busy(error):
            once.end(current)  # the call ended for good: what stays either way
            raise
        if key is not None:
            with _lock:
                _held[key] = True
        changes.undo()
        tables = ",".join(sorted(current.tables))
        logger.info(Event.REQUEST_CONFLICT, extra={"call": shape.what, "tables": tables})
        raise LostCommit(tables) from error
    once.follow(current)
    once.end(current)
    return result


def _take_turn() -> None:
    """The call has its turn from now on, in both databases."""
    from django.db import connections  # noqa: PLC0415 - Django is set up here

    for alias in (CORE, PROGRAM):
        cast("DatabaseWrapper", connections[alias]).take_turn_now()


@contextmanager
def _turn_at_first_write(key: int | None) -> Iterator[None]:
    """Transactions of the block take their turn at the first write, unless `key` lost once."""
    from django.db import connections  # noqa: PLC0415 - Django is set up here

    with _lock:
        late = key is not None and key not in _held
    wrappers = [cast("DatabaseWrapper", connections[alias]) for alias in (CORE, PROGRAM)]
    for wrapper in wrappers:
        wrapper.turn_at_first_write = late
    try:
        yield
    finally:
        for wrapper in wrappers:
            wrapper.turn_at_first_write = False


def _run[R](
    key: int | None,
    run: Callable[[], R],
    shape: Shape[R],
    current: once.Scope,
    *,
    development: bool,
) -> R:
    """The one try: both transactions open, the program database commits first."""
    from django.db import transaction  # noqa: PLC0415 - Django is set up here

    with transaction.atomic(using=PROGRAM), _tracked():
        if key is not None:
            stored = _stored(key, PROGRAM) or _stored(key, CORE)
            if stored is not None:
                return shape.replayed(stored)
        result = run()
        if shape.failed(result):
            transaction.set_rollback(True, using=PROGRAM)
            transaction.set_rollback(True, using=CORE)
            current.followups.clear()
            return result
        main = PROGRAM if PROGRAM in current.written else CORE
        if main == PROGRAM and CORE in current.written:
            _both_written(shape.what, development=development)
        answer = shape.answer_of(result) if key is not None else None
        if key is not None and answer is not None:
            request_ids.record(key, answer, datetime.now(UTC), main)
        return result


def _run_apart[R](key: int | None, run: Callable[[], R], shape: Shape[R], current: once.Scope) -> R:
    """The call without a transaction around it; one that comes twice waits for the first."""
    with _alone(key):
        stored = None if key is None else _stored(key, CORE)
        if stored is not None:
            return shape.replayed(stored)
        try:
            result = run()
            answer = None if shape.failed(result) else shape.answer_of(result)
            if key is not None and answer is not None:
                _note(key, answer)
        finally:
            once.follow(current)
            once.end(current)
        return result


def _stored(key: int, alias: str) -> Answer | None:
    """The answer the call had before, once it is on the disk.

    The process that stored it may have ended between its commit and that (DAT-14).
    """
    from django.db import connections  # noqa: PLC0415 - Django is set up here

    stored = request_ids.answered(key, alias)
    if stored is not None:
        database_engine.wait_for_disk(cast("DatabaseWrapper", connections[alias]).file)
        logger.info(Event.REQUEST_REPEATED, extra={"request_id": request_ids.text(key)})
    return stored


def _note(key: int, answer: Answer) -> None:
    """Stores the answer of a call that ran apart; what it did stays done when that fails."""
    from django.db import transaction  # noqa: PLC0415 - Django is set up here

    try:
        with translated(), transaction.atomic(using=CORE):
            request_ids.record(key, answer, datetime.now(UTC))
    except DatabaseError as error:
        logger.warning(Event.FOLLOWUP_FAILED, extra={"detail": str(error)})


@contextmanager
def _alone(key: int | None) -> Iterator[None]:
    """One call at a time for each ID."""
    if key is None:
        yield
        return
    with _changed:
        _changed.wait_for(lambda: key not in _apart)
        _apart.add(key)
    try:
        yield
    finally:
        with _changed:
            _apart.discard(key)
            _changed.notify_all()


@contextmanager
def _tracked() -> Iterator[None]:
    """Notes which database a statement of the call writes (`once.wrote`)."""
    from django.db import connections  # noqa: PLC0415 - Django is set up here

    with ExitStack() as stack:
        for alias in (CORE, PROGRAM):
            stack.enter_context(connections[alias].execute_wrapper(_watching(alias)))
        yield


def _watching(alias: str) -> Callable[..., object]:
    def watch(execute: Callable[..., object], sql: str, *rest: object) -> object:
        written = _TABLE.match(sql)
        if written:
            once.wrote(alias, written.group(1))
        return execute(sql, *rest)

    return watch


def _both_written(what: str, *, development: bool) -> None:
    """A call wrote both databases; an error of the program (see the module's text)."""
    if development:
        raise TwoDatabasesError(
            f"{what} wrote the core database besides the program database: "
            "put the core write into once.after_commit() or once.after_end()"
        )
    logger.error(Event.REQUEST_TWO_DATABASES, extra={"call": what})
