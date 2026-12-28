"""What a process keeps of the program's documents, and its share of the memory (DAT-07).

A table it asked for as a whole stays in the process with an index for each field it looked by
(`KeptTable`); a change of the file brings only the changed documents into them. All of it is one
participant of the memory regulator, kind `documents`
(platform/memory_regulator.py): what it holds is estimated from the documents' first level, and
above the budget the part used longest ago goes first, over every open file.
"""

import math
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

from sortedcontainers import SortedDict, SortedKeyList

from app.platform import memory_share
from app.platform.memory_regulator import DOCUMENTS

# What a document's field holds for the index: its kind first, so that values of different kinds
# never meet in one comparison. Lists, objects and missing fields are not indexed.
_RANKS: tuple[tuple[type, int], ...] = ((bool, 1), (int, 2), (float, 2), (str, 3))
# What an index takes for each document beside the document's copy: its entry and its key.
_INDEX_ENTRY_BYTES = 160

# Any (QUA-02): documents are schemaless by definition (DAT-07).
type Key = tuple[int, Any]


class Document(dict[str, Any]):
    """A document with the ID it lies under."""

    def __init__(self, value: Mapping[str, Any], doc_id: int) -> None:
        super().__init__(value)
        self.doc_id = doc_id


class Index:
    """Equality and order over one field of one table: its documents by value, then by ID.

    Text, numbers and truth values are indexed, each kind apart: a range over numbers never meets
    a text.

    Args:
        documents: The table's documents.
        field: The field.
    """

    def __init__(self, documents: Iterable[Document], field: str) -> None:
        self._field = field
        self._sorted: SortedKeyList = SortedKeyList(
            (entry for document in documents if (entry := self._entry(document)) is not None),
            key=lambda entry: entry[:2],
        )
        self.used = time.monotonic()

    def _entry(self, document: Document) -> tuple[Key, int, Document] | None:
        key = index_key(document.get(self._field))
        return None if key is None else (key, document.doc_id, document)

    @property
    def size(self) -> int:
        """The bytes it holds beside the documents, estimated."""
        return len(self._sorted) * _INDEX_ENTRY_BYTES

    def add(self, document: Document) -> None:
        """Takes a document in."""
        entry = self._entry(document)
        if entry is not None:
            self._sorted.add(entry)

    def remove(self, document: Document) -> None:
        """Takes a document out, the one that was added."""
        entry = self._entry(document)
        if entry is not None:
            del self._sorted[self._sorted.bisect_key_left(entry[:2])]

    def equal(self, value: object) -> list[Document]:
        """The documents whose field holds the value, by their ID."""
        return self.between(value, value)

    def between(
        self, low: object, high: object, *, inclusive: tuple[bool, bool] = (True, True)
    ) -> list[Document]:
        """The documents whose field lies between two values of one kind, in order."""
        low_key, high_key = index_key(low), index_key(high)
        if low_key is None or high_key is None or low_key[0] != high_key[0]:
            return []
        # Before or after every ID of the documents that hold the value itself.
        first = (low_key, -math.inf if inclusive[0] else math.inf)
        last = (high_key, math.inf if inclusive[1] else -math.inf)
        return [entry[2] for entry in self._sorted.irange_key(first, last)]

    def ordered(self, *, reverse: bool = False) -> list[Document]:
        """Every indexed document, ordered by the field, then by its ID."""
        entries = reversed(self._sorted) if reverse else iter(self._sorted)
        return [entry[2] for entry in entries]


class KeptTable:
    """The documents of one table by their ID, with the indexes this process asked for.

    Args:
        documents: Its documents.
    """

    def __init__(self, documents: Iterable[Document]) -> None:
        self._documents: SortedDict = SortedDict()
        self._indexes: dict[str, Index] = {}
        self._bytes = sys.getsizeof(self._documents)
        self.used = time.monotonic()
        for document in documents:
            self.put(document)

    def __len__(self) -> int:
        """How many documents it holds."""
        return len(self._documents)

    def all(self) -> list[Document]:
        """Every document, by its ID."""
        return list(self._documents.values())

    def index(self, field: str) -> Index:
        """The index over a field, made at its first use."""
        found = self._indexes.get(field)
        if found is None:
            found = self._indexes[field] = Index(self._documents.values(), field)
        found.used = time.monotonic()
        return found

    def put(self, document: Document) -> None:
        """Takes in a new document, or a changed one in place of the old."""
        self.remove(document.doc_id)
        self._documents[document.doc_id] = document
        self._bytes += sys.getsizeof(document)
        for index in self._indexes.values():
            index.add(document)

    def remove(self, doc_id: int) -> None:
        """Takes a document out; one that is not there is no error."""
        document = self._documents.pop(doc_id, None)
        if document is None:
            return
        self._bytes -= sys.getsizeof(document)
        for index in self._indexes.values():
            index.remove(document)

    def keep_only(self, doc_ids: set[int]) -> None:
        """Takes every other document out."""
        for gone in self._documents.keys() - doc_ids:
            self.remove(gone)

    @property
    def size(self) -> int:
        """The bytes of the documents' first level and of the indexes, estimated."""
        return self._bytes + sum(index.size for index in self._indexes.values())

    def drop_oldest_index(self) -> int:
        """Drops the index used longest ago; the bytes it held, 0 without one."""
        if not self._indexes:
            return 0
        field = min(self._indexes, key=lambda name: self._indexes[name].used)
        return self._indexes.pop(field).size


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
