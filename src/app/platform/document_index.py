"""Indexes over the program's documents, and their share of the memory (DAT-07).

What a process keeps of a file besides the documents themselves, indexes and lists it asked for
before, is one participant of the memory regulator, kind `documents`
(platform/memory_regulator.py): what it holds is estimated from the documents' first level, and
above the budget the part used longest ago goes first, over every open file.
"""

import sys
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

from sortedcontainers import SortedKeyList

from app.platform import memory_share
from app.platform.memory_regulator import DOCUMENTS

# What a document's field holds for the index: its kind first, so that values of different kinds
# never meet in one comparison. Lists, objects and missing fields are not indexed.
_RANKS: tuple[tuple[type, int], ...] = ((bool, 1), (int, 2), (float, 2), (str, 3))
# What an index takes for each document beside the document's copy: its entry and its key.
_INDEX_ENTRY_BYTES = 160

# Any (QUA-02): documents are schemaless by definition (DAT-07).
type Key = tuple[int, Any]


class Index[D: Mapping[str, Any]]:
    """Equality and order over one field of one table: a `dict` and a `SortedKeyList`.

    Built from the documents as they are; the reader builds it on first use and drops it when
    the file changes. Text, numbers and truth values are indexed, each kind apart: a range over
    numbers never meets a text.

    Args:
        documents: The table's documents.
        field: The field.
    """

    def __init__(self, documents: Iterable[D], field: str) -> None:
        self._equal: dict[Key, list[D]] = {}
        self._sorted: SortedKeyList = SortedKeyList(key=lambda entry: entry[0])
        self.size = 0  # the bytes it holds, estimated
        for document in documents:
            key = index_key(document.get(field))
            if key is None:
                continue
            self._equal.setdefault(key, []).append(document)
            self._sorted.add((key, document))
            self.size += sys.getsizeof(document) + _INDEX_ENTRY_BYTES

    def equal(self, value: object) -> list[D]:
        """The documents whose field holds the value."""
        key = index_key(value)
        return [] if key is None else list(self._equal.get(key, ()))

    def between(
        self, low: object, high: object, *, inclusive: tuple[bool, bool] = (True, True)
    ) -> list[D]:
        """The documents whose field lies between two values of one kind, in order."""
        low_key, high_key = index_key(low), index_key(high)
        if low_key is None or high_key is None or low_key[0] != high_key[0]:
            return []
        found = self._sorted.irange_key(low_key, high_key, inclusive=inclusive)
        return [document for _, document in found]

    def ordered(self, *, reverse: bool = False) -> list[D]:
        """Every indexed document, ordered by the field; equal values keep their order."""
        entries = reversed(self._sorted) if reverse else iter(self._sorted)
        return [document for _, document in entries]


def index_key(value: object) -> Key | None:
    """The key of a value in an index; `None` for one that is not indexed."""
    for kind, rank in _RANKS:
        if isinstance(value, kind):
            return rank, value
    return None


_counts_lock = threading.Lock()
_counts = [0, 0]  # hits and misses of what this process keeps of its documents


def counted(*, hit: bool) -> None:
    """Notes one use of an index or a kept list, for the memory regulator."""
    with _counts_lock:
        _counts[0 if hit else 1] += 1


class Holder(Protocol):
    """An open file with what the process keeps of it."""

    def cached_bytes(self) -> int:
        """What it holds, estimated."""

    def drop_oldest(self) -> int:
        """Drops the part used longest ago; the bytes it held, 0 for none."""

    def oldest_use(self) -> float | None:
        """When that part was used; `None` while there is none."""


class DocumentsShare(memory_share.Participant):
    """What the process keeps of every open file, as one participant, kind `documents`.

    Args:
        files: The open files of this process.
    """

    def __init__(self, files: Callable[[], Sequence[Holder]]) -> None:
        super().__init__(DOCUMENTS)
        self._files = files
        self._limit = memory_share.limit(DOCUMENTS)

    def current_bytes(self) -> int:
        """What the caches of every open file hold, estimated."""
        return sum(documents.cached_bytes() for documents in self._files())

    def units(self) -> int:
        """1 when the process reads documents."""
        return 1 if self._files() else 0

    def hits(self) -> tuple[int, int]:
        """Hits and misses of the indexes and the kept lists."""
        with _counts_lock:
            return _counts[0], _counts[1]

    def set_limit(self, limit: int) -> None:
        """Takes the new limit and drops what lies above it."""
        self._limit = limit
        self.shrink()

    def shrink(self) -> None:
        """Drops the parts used longest ago, over every file, until the rest fits."""
        files = self._files()
        total = sum(documents.cached_bytes() for documents in files)
        while total > self._limit:
            used = [(documents.oldest_use(), documents) for documents in files]
            candidates = [(at, documents) for at, documents in used if at is not None]
            if not candidates:
                return
            freed = min(candidates, key=lambda pair: pair[0])[1].drop_oldest()
            if not freed:
                return
            total -= freed
