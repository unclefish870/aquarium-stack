"""TinyDB for the program's documents: read in every process, written by the scribe (DAT-07).

Part of the base. Everything relational, counters and values that change often belong in SQLite;
working data never comes here (DAT-01). The program's documents live in `/config/documents/`, one
file per group (`<group>.tinydb`), so that a write replaces one group and the readers of the others
keep their caches. The shipped ones are read from reference/seed/reference.json and never written
(DAT-03).

Reading: every process keeps one open instance per file (`Documents.of`). Before each access it
compares the file's inode, modification time and size with those it read; when one changed, it
reads the file again and empties its caches: the query cache of each table (tinydb-smartcache,
mended in `DocumentTable`) and the indexes (`Index` in platform/document_index.py). A reader never
writes; its storage refuses it. The shipped documents are read once.

The caches of every file of a process are one participant of the memory regulator, kind
`documents` (platform/memory_regulator.py, `DocumentsShare`): what they hold is estimated from the
documents' first level, which each cached result copies, and above the budget the query cache or
index used longest ago goes first.

Writing: only through the scribe (platform/document_writer.py), which bundles the changes of every
process into one write per file, under the file's lock, atomically with `fsync` (BAK-02). A change
sets a document under its ID, whole, or deletes it (platform/document_record.py); nothing is
appended or counted up, so that a change sent again after the scribe ended in the middle does no
harm.

The format stays TinyDB's JSON, written by `files.encode_json`: indented by 2, keys sorted, UTF-8
(FMT-03).
"""

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, ClassVar, cast

from tinydb.queries import QueryLike
from tinydb.storages import Storage
from tinydb.table import Document, Table
from tinydb_smartcache import SmartCacheTable

from app.platform import memory_share
from app.platform.document_format import GROUP, DocumentsError, Tables, decode
from app.platform.document_index import DocumentsShare, Index, counted

# A group's file: `<group>.tinydb` in the documents' folder.
SUFFIX = ".tinydb"
# The documents' folder in /config and in a backup, and their files' name from another variant.
_FOLDER = "documents"
_TEXT_SUFFIX = ".json"
_NOT_READ = (-1, -1, -1)
# The query results each table keeps at most; the memory regulator's budget bounds their bytes.
QUERY_CACHE_SIZE = 128

type FileState = tuple[int, int, int]


def group_file(folder: Path, group: str) -> Path:
    """The file of a group of documents.

    Raises:
        ValueError: The group is no lowercase name (`GROUP`).
    """
    if not GROUP.fullmatch(group):
        raise ValueError(group)
    return folder / f"{group}{SUFFIX}"


def shipped_file(seed: Path) -> Path:
    """The shipped documents: the text in Git itself (DAT-03)."""
    return seed / f"reference{_TEXT_SUFFIX}"


def document_bytes(document: Mapping[str, Any]) -> int:
    """About how many bytes of its file a document takes: indented, two levels deep."""
    text = json.dumps(document, indent=2, ensure_ascii=False)
    return len(text.encode()) + 4 * text.count("\n")


def backup_name(relative: str) -> str:
    """The name of a file of /config in a backup: its own, since the documents are JSON already."""
    return relative


def copy_into_backup(source: Path, target: Path) -> bool:  # noqa: ARG001 - as in every variant
    """Whether this copied a file for a backup; here every file of documents is copied as it is."""
    return False


def readable_from_backup(relative: str) -> bool:  # noqa: ARG001 - as in every variant
    """Whether this variant reads a file of a backup; this one reads those of every variant."""
    return True


def take_from_backup(folder: Path) -> None:
    """Gives the documents of a backup the names this variant reads them under (BAK-04).

    One from a program of Aquarium Cove holds them in the same format as `<group>.json`.

    Args:
        folder: The unpacked backup, before it is switched in.
    """
    for file in (folder / _FOLDER).glob(f"*{_TEXT_SUFFIX}"):
        file.rename(file.with_suffix(SUFFIX))


def keep(current: Path, restored: Path) -> bool:  # noqa: ARG001 - as in every variant
    """Whether this copied documents a restore keeps; here a plain copy of the file is enough."""
    return False


def build_shipped(seed: Path, *, stale: bool = False) -> None:
    """Builds the shipped documents; here the text in Git is what the program reads."""


def close_connections() -> None:
    """Closes this thread's connections to documents; here none stays open after a read."""


def read_file(path: Path) -> tuple[Tables, FileState | None]:
    """A file's tables and the state they were read in; a missing file holds none.

    Raises:
        DocumentsError: `documents_damaged`, the file cannot be read or is damaged.
    """
    fd, tables, state = _read_open(path)
    if fd is not None:
        os.close(fd)
    return tables, state


def _read_open(path: Path) -> tuple[int | None, Tables, FileState | None]:
    """A file's tables, the state they were read in, and the file still open; `None` if missing.

    The state comes from the open file itself, so that it always belongs to the content read.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, {}, None
    except OSError as error:
        raise DocumentsError("documents_damaged", file=str(path)) from error
    try:
        status = os.fstat(fd)
        with os.fdopen(os.dup(fd), "rb") as file:
            tables = decode(file.read(), path)
    except OSError as error:
        os.close(fd)
        raise DocumentsError("documents_damaged", file=str(path)) from error
    except DocumentsError:
        os.close(fd)
        raise
    return fd, tables, (status.st_ino, status.st_mtime_ns, status.st_size)


def file_state(path: Path) -> FileState | None:
    """Inode, modification time and size of a file; `None` for a missing one."""
    try:
        status = path.stat()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise DocumentsError("documents_damaged", file=str(path)) from error
    return status.st_ino, status.st_mtime_ns, status.st_size


# smartcache brings no types, so mypy sees `Any` as the base class.
class DocumentTable(SmartCacheTable):  # type: ignore[misc]  # smartcache brings no types
    """TinyDB with smartcache, Aquarium edition: TinyDB 4.9's table with a query cache.

    The query cache stays up to date on a change instead of being emptied. tinydb-smartcache 2.0.0
    is written for TinyDB 4.0; with the methods below the table works with 4.9:

    - `insert`, `insert_multiple`, `update` put each document into the cached results with its
      `doc_id`, and `insert_multiple` reads a generator once;
    - `update` takes an updated document out of every cached result and puts it into those it
      matches now, also where a result did not hold it before;
    - `remove` drops documents from the cached results without skipping one;
    - `get` knows `doc_ids` (TinyDB 4.8) and returns a copy;
    - `search` caches only the queries that say they can be cached (`is_cacheable`), and returns
      copies, which a caller may change;
    - `update_multiple` empties the cache, which then fills again.

    The program's readers never change a table (their storage refuses it); the writing methods
    keep the class right for anyone who uses it with a writable storage.
    """

    def insert(self, document: Mapping[str, Any]) -> int:
        """Inserts a document and adds it, with its ID, to the cached results it matches."""
        doc_id = Table.insert(self, document)
        self._add_to_cache([Document(document, doc_id)])
        return doc_id

    def insert_multiple(self, documents: Iterable[Mapping[str, Any]]) -> list[int]:
        """Inserts documents and adds them, with their IDs, to the cached results they match."""
        given = list(documents)
        doc_ids = Table.insert_multiple(self, given)
        self._add_to_cache([Document(d, i) for d, i in zip(given, doc_ids, strict=True)])
        return doc_ids

    def update(
        self,
        fields: Mapping[str, Any] | Callable[[dict[str, Any]], None],
        cond: QueryLike | None = None,
        doc_ids: Iterable[int] | None = None,
    ) -> list[int]:
        """Updates documents and replaces them in the cached results."""
        updated = Table.update(self, fields, cond, doc_ids)  # type: ignore[arg-type]  # TinyDB's own `update` is typed narrower than it takes
        self._drop_from_cache(set(updated))
        found = Table.get(self, doc_ids=list(updated)) if updated else []
        self._add_to_cache(found)
        return updated

    def update_multiple(self, updates: Iterable[tuple[Any, QueryLike]]) -> list[int]:
        """Updates documents by several queries; the cache starts empty again."""
        updated = Table.update_multiple(self, updates)
        self.clear_cache()
        return updated

    def remove(
        self, cond: QueryLike | None = None, doc_ids: Iterable[int] | None = None
    ) -> list[int]:
        """Removes documents and drops them from the cached results."""
        removed = Table.remove(self, cond, doc_ids)
        self._drop_from_cache(set(removed))
        return removed

    def get(
        self,
        cond: QueryLike | None = None,
        doc_id: int | None = None,
        doc_ids: list[int] | None = None,
    ) -> Document | list[Document] | None:
        """One document by query or ID, or several by IDs; a cached query answers from the cache."""
        if doc_id is None and doc_ids is None and cond is not None:
            cached = self._query_cache.get(cond)
            if cached is not None:
                return Document(cached[0], cached[0].doc_id) if cached else None
        get: Callable[..., Document | list[Document] | None] = Table.get  # its overloads
        return get(self, cond, doc_id, doc_ids)

    def search(self, cond: QueryLike) -> list[Document]:
        """The documents a query matches, copies; cached unless the query says it cannot be."""
        cached = self._query_cache.get(cond)
        counted(hit=cached is not None)
        if cached is not None:
            return [Document(d, d.doc_id) for d in cached]
        found = [doc for doc in self if cond(doc)]
        cacheable: Callable[[], bool] = getattr(cond, "is_cacheable", lambda: True)
        if cacheable():
            self._query_cache[cond] = [Document(d, d.doc_id) for d in found]
        return found

    def _add_to_cache(self, documents: list[Document]) -> None:
        for query in self._query_cache.lru:
            results = self._query_cache.cache.get(query)  # without moving it in the LRU order
            if results is not None:
                results.extend(Document(d, d.doc_id) for d in documents if query(d))

    def _drop_from_cache(self, doc_ids: set[int]) -> None:
        if not doc_ids:
            return
        for query in self._query_cache.lru:
            results = self._query_cache.cache.get(query)
            if results is not None:
                results[:] = [d for d in results if d.doc_id not in doc_ids]


class _Snapshot(Storage):
    """The tables of one file as its reader last read them; writing is refused."""

    def __init__(self, documents: Documents) -> None:
        self._documents = documents

    def read(self) -> Tables:
        return self._documents.snapshot

    def write(self, data: Tables) -> None:  # noqa: ARG002 - TinyDB's interface
        raise DocumentsError("documents_read_only", file=str(self._documents.path))


class Documents:
    """One file of documents, open for reading in this process; `Documents.of` gives it.

    Every method takes a lock: a web worker's threads share the instance, and TinyDB is not made
    for threads. What it returns are copies of the documents' first level; their inner lists and
    objects belong to the cache and are not to be changed.

    It keeps the file it read last open: while it does, the file system cannot give that file's
    inode number to a new file, so a new version always has another inode, even when it has the
    same size and its modification time falls into the same tick of the kernel's clock.

    Args:
        path: The file.
        shipped: A shipped file, read once and never again.
    """

    _open: ClassVar[dict[Path, Documents]] = {}
    _open_lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, path: Path, *, shipped: bool = False) -> None:
        self.path = path
        self._shipped = shipped
        self._lock = threading.RLock()
        self._state: FileState | None = _NOT_READ
        self._fd: int | None = None
        self.snapshot: Tables = {}
        self._storage = _Snapshot(self)
        self._tables: dict[str, DocumentTable] = {}
        self._indexes: dict[tuple[str, str], Index[Document]] = {}
        # When each table's query cache and each index was used last, for `drop_oldest`.
        self._used: dict[tuple[str, str], float] = {}

    @classmethod
    def of(cls, path: Path, *, shipped: bool = False) -> Documents:
        """The one open instance of a file in this process."""
        with cls._open_lock:
            found = cls._open.get(path)
            if found is None:
                found = cls._open[path] = cls(path, shipped=shipped)
            return found

    @classmethod
    def forget_all(cls) -> None:
        """Closes every open instance, for a process that starts over, such as a test."""
        with cls._open_lock:
            for documents in cls._open.values():
                documents.close()
            cls._open.clear()

    def close(self) -> None:
        """Closes the file it read last; the next access reads it again."""
        with self._lock:
            if self._fd is not None:
                os.close(self._fd)
            self._fd, self._state = None, _NOT_READ

    def get(self, table: str, doc_id: int) -> Document | None:
        """A document by its ID."""
        memory_share.look()
        with self._lock:
            return cast("Document | None", self._table(table).get(doc_id=doc_id))

    def all(self, table: str) -> list[Document]:
        """Every document of a table."""
        memory_share.look()
        with self._lock:
            found: list[Document] = self._table(table).all()
            return found

    def search(self, table: str, cond: QueryLike) -> list[Document]:
        """The documents a TinyDB query matches; repeated queries come from the query cache."""
        memory_share.look()
        with self._lock:
            found: list[Document] = self._table(table).search(cond)
            self._used[(table, "")] = time.monotonic()
            return found

    def equal(self, table: str, field: str, value: object) -> list[Document]:
        """The documents whose field holds the value, through the field's index."""
        memory_share.look()
        with self._lock:
            return _copies(self._index(table, field).equal(value))

    def between(
        self,
        table: str,
        field: str,
        low: object,
        high: object,
        *,
        inclusive: tuple[bool, bool] = (True, True),
    ) -> list[Document]:
        """The documents whose field lies between two values, in order, through the index."""
        memory_share.look()
        with self._lock:
            index = self._index(table, field)
            return _copies(index.between(low, high, inclusive=inclusive))

    def ordered(self, table: str, field: str, *, reverse: bool = False) -> list[Document]:
        """The documents with the field, ordered by it, through the index."""
        memory_share.look()
        with self._lock:
            return _copies(self._index(table, field).ordered(reverse=reverse))

    def tables(self) -> set[str]:
        """The names of the tables in the file."""
        with self._lock:
            self._fresh()
            return set(self.snapshot)

    def _table(self, name: str) -> DocumentTable:
        self._fresh()
        table = self._tables.get(name)
        if table is None:
            table = self._tables[name] = DocumentTable(
                self._storage, name, cache_size=QUERY_CACHE_SIZE
            )
        return table

    def _index(self, table: str, field: str) -> Index[Document]:
        self._fresh()
        index = self._indexes.get((table, field))
        counted(hit=index is not None)
        if index is None:
            documents = self._table(table).all()
            index = self._indexes[(table, field)] = Index(documents, field)
        self._used[(table, field)] = time.monotonic()
        return index

    def stored_bytes(self) -> int:
        """How many bytes the documents take on the disk; 0 without a file."""
        try:
            return self.path.stat().st_size
        except FileNotFoundError:
            return 0

    def cached_bytes(self) -> int:
        """What the query caches and indexes of the file hold, estimated."""
        with self._lock:
            return sum(self._sizes().values())

    def _sizes(self) -> dict[tuple[str, str], int]:
        """The bytes of each query cache (field empty) and each index."""
        sizes = {(table, field): index.size for (table, field), index in self._indexes.items()}
        for name, table in self._tables.items():
            results = table._query_cache.cache.values()  # smartcache's own
            held = sum(sys.getsizeof(d) for found in results for d in found)
            if held:
                sizes[(name, "")] = held
        return sizes

    def drop_oldest(self) -> int:
        """Drops the query cache or index used longest ago; the bytes it held, 0 for none."""
        with self._lock:
            sizes = self._sizes()
            if not sizes:
                return 0
            oldest = min(sizes, key=lambda part: self._used.get(part, 0.0))
            table, field = oldest
            if field:
                del self._indexes[oldest]
            else:
                self._tables[table].clear_cache()
            self._used.pop(oldest, None)
            return sizes[oldest]

    def oldest_use(self) -> float | None:
        """When the part used longest ago was used; `None` while it holds no cache."""
        with self._lock:
            sizes = self._sizes()
            return min((self._used.get(part, 0.0) for part in sizes), default=None)

    def _fresh(self) -> None:
        """Reads the file again when it changed since the last read, and empties the caches."""
        if self._shipped and self._state != _NOT_READ:
            return
        if self._state != _NOT_READ and file_state(self.path) == self._state:
            return
        fd, tables, state = _read_open(self.path)
        if self._shipped and fd is not None:
            os.close(fd)  # read once: nothing to compare later
            fd = None
        if self._fd is not None:
            os.close(self._fd)
        self._fd, self.snapshot, self._state = fd, tables, state
        self._tables.clear()  # their query caches with them
        self._indexes.clear()
        self._used.clear()


def _copies(documents: list[Document]) -> list[Document]:
    return [Document(d, d.doc_id) for d in documents]


def _open_files() -> list[Documents]:
    with Documents._open_lock:  # the class's own registry
        return list(Documents._open.values())


SHARE = memory_share.join(DocumentsShare(_open_files))
