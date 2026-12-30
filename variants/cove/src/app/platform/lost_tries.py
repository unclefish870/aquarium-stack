"""What a call changes besides the databases, such as a file, when its try is lost (DAT-11).

A call reads first and has its turn only from its first write on (platform/once_run.py). Had someone
else committed meanwhile, or does its turn not come in time, the databases take everything back and
the call comes again. A file or a document would stay: the next try would find its own change and
answer that someone else made it. So whoever changes something there says so:

- `before_change`, for what takes a moment, such as a document: the call takes its turn now, so it
  is refused before the change or not at all.
- `when_lost`, for what takes long, such as the bytes of an upload, for which nobody else shall
  wait: what takes the change back when the try is lost.

Outside such a call, both leave everything as it is.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.kernel.events import Event

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Try:
    """One try of a call.

    Attributes:
        take_turn: Takes its turn to write, if it does not have it yet.
        undone: What takes its changes back, in their order.
    """

    take_turn: Callable[[], None]
    undone: list[Callable[[], None]] = field(default_factory=list)

    def undo(self) -> None:
        """Takes the changes back, the last one first; one that fails keeps no other from it."""
        for take_back in reversed(self.undone):
            try:
                take_back()
            except Exception as error:
                logger.warning(Event.FOLLOWUP_FAILED, extra={"detail": str(error)})
        self.undone.clear()


_TRY: ContextVar[Try | None] = ContextVar("lost_tries_try", default=None)


@contextmanager
def trying(current: Try) -> Iterator[None]:
    """Marks the code inside as one try of a call."""
    token = _TRY.set(current)
    try:
        yield
    finally:
        _TRY.reset(token)


def before_change() -> None:
    """Takes the turn of the call that runs now, before a change that is done in a moment.

    Raises:
        LostTurn: Someone else committed since the call began, or its turn did not come in time;
            it comes again.
    """
    current = _TRY.get()
    if current is not None:
        current.take_turn()


def when_lost(take_back: Callable[[], None]) -> None:
    """Keeps what takes a change back that is done, should the try of the call be lost."""
    current = _TRY.get()
    if current is not None:
        current.undone.append(take_back)
