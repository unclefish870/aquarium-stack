"""The program's documents in SQLite's key-value store `dbm.sqlite3` (DAT-07).

Part of the base. Everything relational, counters and values that change often belong in the
databases of the ORM; working data never comes here (DAT-01). The program's documents live in
`/config/documents/`, one file per group (`<group>.dbm`), so that a write locks one group only. The
shipped ones are built into the image from the text in Git (`build_shipped`) and never written
(DAT-03).

A file holds one entry per document, under `<table>/<id>`, its value the document's JSON
(`encode_json`), and one entry `_version`, a number every write counts up.

Reading: every thread keeps one connection per file open (`dbm.sqlite3` ties a connection to its
thread) and reads the state of one moment, while another process writes. One document is read from
the file each time. What reads a whole table, `all`, `equal`, `between` and `ordered`, keeps the
documents and indexes in the process (platform/document_index.py) as long as `_version` stays; the
memory regulator bounds them.

Writing: every process writes itself (platform/document_writer.py).

`dbm.sqlite3` offers a mapping of keys and values. A transaction over several documents and the
range of one table need its connection, the attribute `_cx`; only this module uses it, and a
structural test says when a new Python has none.

A file here is a SQLite database like the program's own: it is opened in `opening()` and holds the
lock `users` meanwhile (platform/database_engine.py), its own and the one of the whole folder, so
that a restore waits until nobody has any of them open (`in_place`).
"""

import dbm.sqlite3
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

from app.platform import database_engine, memory_share
from app.platform.database import shared_file
from app.platform.document_format import GROUP, DocumentsError, Tables, decode, encode
from app.platform.document_index import DocumentsShare, Index, counted
from app.platform.files import decode_json, encode_json

# A group's file: `<group>.dbm` in the documents' folder.
SUFFIX = ".dbm"
# The documents' folder in /config and in a backup, and the name of their files there.
_FOLDER = "documents"
_TEXT_SUFFIX = ".json"
# The entry every write counts up. It starts at a random number, so that a file made anew never
# passes for the one it replaced.
_VERSION = b"_version"
_FIRST_VERSION_MOST = 2**62
# How long a connection waits for a lock of SQLite, such as a foreign program's, before it fails.
_BUSY_MS = 30_000
# The page cache of one connection, in KiB; each thread has one per file.
_CACHE_KIB = 256
# What an entry takes beside its value, about: its key twice, in the table and in the index.
_ENTRY_BYTES = 80
# The least that must be free in a file before it is written anew without the free pages.
_SHRINK_BYTES = 256 * 1024

type Key = tuple[str, int]
"""A document: its table and its ID."""


class Document(dict[str, Any]):  # Any (QUA-02): documents are schemaless by definition (DAT-07)
    """A document with the ID it lies under."""

    def __init__(self, value: Mapping[str, Any], doc_id: int) -> None:
        super().__init__(value)
        self.doc_id = doc_id


def group_file(folder: Path, group: str) -> Path:
    """The file of a group of documents.

    Raises:
        ValueError: The group is no lowercase name (`GROUP`).
    """
    if not GROUP.fullmatch(group):
        raise ValueError(group)
    return folder / f"{group}{SUFFIX}"


def shipped_file(seed: Path) -> Path:
    """The shipped documents, built beside the reference database (`build_shipped`)."""
    return seed.parent / f"reference{SUFFIX}"


@contextmanager
def in_place(folder: Path) -> Iterator[None]:
    """Keeps the files of documents in their place while the block runs (BAK-04).

    The folder has the lock files of a database of its own (platform/database_engine.py): a
    restore's switch takes them alone, whatever files there are before and after it.

    Raises:
        sqlite3.OperationalError: The locks cannot be taken.
        ConfigError: The folder of the lock files cannot be used.
    """
    lock = _entered(folder)
    try:
        yield
    finally:
        os.close(lock)


def _entered(folder: Path) -> int:
    database_engine.load()
    with database_engine.opening(folder):
        return database_engine.used(folder)


class Store:
    """One thread's open connection to a file of documents.

    Args:
        path: The file.
        shipped: A shipped file, which nobody writes: read without any lock.
        create: Make the file when it is missing.

    Raises:
        sqlite3.Error: SQLite cannot open it.
        ConfigError: The folder of the lock files cannot be used.
    """

    def __init__(self, path: Path, *, shipped: bool = False, create: bool = False) -> None:
        self._locks: list[int] = []
        self._store: Any = None  # Any (QUA-02): `dbm.sqlite3` names no type for what it opens
        try:
            if shipped:
                self._store = _opened(path, "r")
                self.identity = _identity(path)
                return
            self._locks.append(_entered(path.parent))
            with database_engine.opening(path):
                if create:
                    database_engine.check_beside(path)
                    shared_file(path)  # any user ID of group 0 writes it (CTR-13)
                self._locks.append(database_engine.used(path))
                # `dbm.sqlite3` would leave its connection to a file that is no database open.
                name = database_engine.uri(path, created=True)
                with closing(sqlite3.connect(name, uri=True)) as probe:
                    has_table = _has_table(probe, new=create)
                # `c` also for a file without its table: a process that was killed between making
                # the two left it so, and it holds no documents yet. Else `w`, which leaves its
                # time.
                self._store = _opened(path, "w" if has_table else "c")
                self.identity = _identity(path)
            self.cx.execute(f"PRAGMA busy_timeout = {_BUSY_MS}")
            self.cx.execute(f"PRAGMA cache_size = -{_CACHE_KIB}")
            # Every commit on disk when it returns (DAT-14).
            self.cx.execute("PRAGMA synchronous = FULL")
        except BaseException:
            self.close()
            raise

    @property
    def cx(self) -> sqlite3.Connection:
        """The connection behind the store."""
        connection: sqlite3.Connection = self._store._cx
        return connection

    def __del__(self) -> None:
        """A thread that ended without `close_connections` leaves its stores: they close here."""
        with suppress(sqlite3.Error, OSError):
            self.close()

    def close(self) -> None:
        """Closes the connection, then lets go of the file."""
        store, self._store = self._store, None
        locks, self._locks = self._locks, []
        try:
            if store is not None:
                store.close()
        finally:
            for lock in locks:
                os.close(lock)

    @contextmanager
    def transaction(self, *, writing: bool = False) -> Iterator[None]:
        """One transaction: the state of one moment, or changes that count whole or not at all."""
        self.cx.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        try:
            yield
        except BaseException:
            if self.cx.in_transaction:
                self.cx.execute("ROLLBACK")
            raise
        try:
            self.cx.execute("COMMIT")
        except BaseException:
            if self.cx.in_transaction:
                self.cx.execute("ROLLBACK")
            raise

    def version(self) -> int:
        """The number of the last write; 0 for a file nobody wrote yet."""
        found = self.value(_VERSION)
        return 0 if found is None else int(found)

    def value(self, key: bytes) -> bytes | None:
        """The value of an entry; `None` without it."""
        row = self.cx.execute("SELECT value FROM Dict WHERE key = ?", (key,)).fetchone()
        return None if row is None else bytes(row[0])

    def document(self, key: Key) -> bytes | None:
        """A document as it is stored; `None` without it."""
        return self.value(_key(key))

    def documents(self, table: str | None = None) -> Iterator[tuple[Key, bytes]]:
        """The documents of a table, or of every one, as they are stored."""
        if table is None:
            rows = self.cx.execute("SELECT key, value FROM Dict ORDER BY key")
        else:
            start = f"{table}/".encode()
            rows = self.cx.execute(
                "SELECT key, value FROM Dict WHERE key >= ? AND key < ?",
                (start, start[:-1] + bytes([start[-1] + 1])),
            )
        for key, value in rows:
            parsed = _parsed(bytes(key))
            if parsed is not None and table in {None, parsed[0]}:
                yield parsed, bytes(value)

    def change(self, documents: Mapping[Key, bytes | None]) -> None:
        """Sets or deletes documents in one transaction and counts the version up."""
        with self.transaction(writing=True):
            for key, value in documents.items():
                if value is None:
                    self.cx.execute("DELETE FROM Dict WHERE key = ?", (_key(key),))
                else:
                    self._set(_key(key), value)
            before = self.version() or secrets.randbelow(_FIRST_VERSION_MOST)
            self._set(_VERSION, str(before + 1).encode())

    def used_bytes(self) -> int:
        """The bytes of the pages in use."""
        return (self._number("page_count") - self._number("freelist_count")) * self._page_bytes()

    def shrink(self) -> None:
        """Gives the disk back what deleted documents held, once that is worth the work.

        SQLite keeps the pages for the next documents; here the whole file is written anew without
        them. A reader that is in the middle keeps the file as it is until the next time.
        """
        free = self._number("freelist_count")
        if free * self._page_bytes() < _SHRINK_BYTES or 4 * free < self._number("page_count"):
            return
        self.cx.execute("VACUUM")
        self.cx.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    def _number(self, pragma: str) -> int:
        return int(self.cx.execute(f"PRAGMA {pragma}").fetchone()[0])

    def _page_bytes(self) -> int:
        return self._number("page_size")

    def _set(self, key: bytes, value: bytes) -> None:
        self.cx.execute("REPLACE INTO Dict (key, value) VALUES (?, ?)", (key, value))


def _has_table(probe: sqlite3.Connection, *, new: bool) -> bool:
    """Whether the documents' table is in the file, which is a database.

    Raises:
        sqlite3.Error: The file cannot be read, or is none.
    """
    found = probe.execute("SELECT 1 FROM sqlite_schema WHERE name = 'Dict'").fetchone()
    # SQLite takes the rest of a file shorter than a page for an empty database.
    if not new and probe.execute("PRAGMA page_count").fetchone() == (0,):
        raise sqlite3.DatabaseError("the file holds no page of a database")
    return found is not None


def _opened(path: Path, flag: str) -> Any:
    """`dbm.sqlite3.open` with SQLite's own error, which the module hides behind its own."""
    try:
        return dbm.sqlite3.open(path, flag, 0o660)  # type: ignore[arg-type]  # one of its flags
    except dbm.sqlite3.error as error:
        cause = error.__cause__ or error.__context__
        if isinstance(cause, sqlite3.Error):
            raise cause from None
        raise sqlite3.OperationalError(str(error)) from error


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino


def _state(path: Path) -> tuple[int, ...] | None:
    """The file in its place and its last change, since a new file may get the number of an old."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_ctime_ns


def _key(key: Key) -> bytes:
    return f"{key[0]}/{key[1]}".encode()


def _parsed(key: bytes) -> Key | None:
    """The table and ID of an entry; `None` for one that is no document."""
    table, slash, number = key.decode("utf-8", "replace").rpartition("/")
    return (table, int(number)) if slash and number.isdecimal() else None


def decoded(value: bytes, path: Path) -> dict[str, Any]:
    """A document as it is stored.

    Raises:
        DocumentsError: `documents_damaged`, it is no JSON object.
    """
    try:
        found = decode_json(value)
    except json.JSONDecodeError as error:
        raise DocumentsError("documents_damaged", file=str(path)) from error
    if not isinstance(found, dict):
        raise DocumentsError("documents_damaged", file=str(path))
    return found


@contextmanager
def readable(path: Path) -> Iterator[None]:
    """An error of SQLite or of the disk while reading becomes `documents_damaged`."""
    try:
        yield
    except (sqlite3.Error, OSError, ValueError) as error:
        raise DocumentsError("documents_damaged", file=str(path)) from error


def is_damaged(error: DocumentsError) -> bool:
    """Whether the file itself is damaged, not only out of reach now: locked, or a failing disk."""
    # Python raises these for what keeps SQLite from the file, and `DatabaseError` for a damage.
    return not isinstance(error.__cause__, sqlite3.OperationalError | OSError)


class _Mine(threading.local):
    """This thread's open stores, by their file."""

    def __init__(self) -> None:
        self.stores: dict[Path, tuple[Store, int]] = {}


_MINE = _Mine()


class Documents:
    """One file of documents, open for reading in this process; `Documents.of` gives it.

    What it returns are copies of the documents' first level; their inner lists and objects belong
    to the cache and are not to be changed.

    Args:
        path: The file.
        shipped: A shipped file, which never changes.
    """

    _open: ClassVar[dict[Path, Documents]] = {}
    _open_lock: ClassVar[threading.Lock] = threading.Lock()
    # Counted up by `let_go`: each thread then closes the connections it still has.
    _round: ClassVar[int] = 0

    def __init__(self, path: Path, *, shipped: bool = False) -> None:
        self.path = path
        self._shipped = shipped
        self._lock = threading.RLock()
        self._version: int | None = None  # of what is kept
        self._given_up: tuple[int, ...] | None = None  # the damaged file nobody opens any more
        self._kept: dict[str, list[Document]] = {}
        self._sizes: dict[tuple[str, str], int] = {}
        self._indexes: dict[tuple[str, str], Index[Document]] = {}
        # When each kept table (field empty) and each index was used last, for `drop_oldest`.
        self._used: dict[tuple[str, str], float] = {}

    @classmethod
    def of(cls, path: Path, *, shipped: bool = False) -> Documents:
        """The one instance of a file in this process."""
        with cls._open_lock:
            found = cls._open.get(path)
            if found is None:
                found = cls._open[path] = cls(path, shipped=shipped)
            return found

    def give_up(self) -> None:
        """Opens the damaged file now in its place no more, until another one is there."""
        self._given_up = _state(self.path)

    @classmethod
    def let_go(cls) -> None:
        """Closes this thread's connections now, those of another thread at its next use."""
        with cls._open_lock:
            cls._round += 1
        close_connections()

    @classmethod
    def forget_all(cls) -> None:
        """Forgets every file, for a process that starts over, such as a test.

        This thread's connections close now, those of another thread at its next use or its end.
        """
        with cls._open_lock:
            cls._open.clear()
        cls.let_go()

    def get(self, table: str, doc_id: int) -> Document | None:
        """A document by its ID, read from the file."""
        memory_share.look()
        with self._reading() as store:
            value = None if store is None else store.document((table, doc_id))
        return None if value is None else Document(decoded(value, self.path), doc_id)

    def all(self, table: str) -> list[Document]:
        """Every document of a table, by its ID."""
        memory_share.look()
        with self._lock:
            return _copies(self._whole(table))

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
        with self._reading() as store:
            return set() if store is None else {key[0] for key, _ in store.documents()}

    @contextmanager
    def _reading(self) -> Iterator[Store | None]:
        """This thread's connection; `None` for a missing file. After an error it is closed."""
        with readable(self.path):
            store = self._store()
            try:
                yield store
            except BaseException:
                _close(self.path)
                raise

    def _store(self) -> Store | None:
        """The connection to the file now in its place; one to another file is closed."""
        held = _MINE.stores.get(self.path)
        try:
            now = _identity(self.path)
        except FileNotFoundError:
            now = None
        if held is not None:
            store, opened_in = held
            if store.identity == now and opened_in == Documents._round:
                return store
            _close(self.path)
        if now is None or (not self._shipped and not database_engine.made(self.path)):
            return None
        if self._given_up is not None and self._given_up == _state(self.path):
            raise DocumentsError("documents_damaged", file=str(self.path))
        opened = Store(self.path, shipped=self._shipped)
        _MINE.stores[self.path] = (opened, Documents._round)
        return opened

    def _whole(self, table: str) -> list[Document]:
        """The documents of a table as this process keeps them, read again after a change."""
        with self._reading() as store:
            if store is None:
                self._keep_nothing()
                return []
            with store.transaction():
                version = store.version()
                if version != self._version:
                    self._keep_nothing()
                    self._version = version
                found = self._kept.get(table)
                counted(hit=found is not None)
                if found is None:
                    found = sorted(
                        (
                            Document(decoded(value, self.path), key[1])
                            for key, value in store.documents(table)
                        ),
                        key=lambda document: document.doc_id,
                    )
                    self._kept[table] = found
                    self._sizes[(table, "")] = sum(sys.getsizeof(one) for one in found)
        self._used[(table, "")] = time.monotonic()
        return found

    def _index(self, table: str, field: str) -> Index[Document]:
        documents = self._whole(table)  # first: a change of the file drops the index
        index = self._indexes.get((table, field))
        if index is None:
            index = self._indexes[(table, field)] = Index(documents, field)
            self._sizes[(table, field)] = index.size
        self._used[(table, field)] = time.monotonic()
        return index

    def _keep_nothing(self) -> None:
        self._version = None
        self._kept.clear()
        self._indexes.clear()
        self._sizes.clear()
        self._used.clear()

    def stored_bytes(self) -> int:
        """How many bytes the documents take on the disk, freed pages left out; 0 without a file."""
        with self._reading() as store:
            return 0 if store is None else store.used_bytes()

    def cached_bytes(self) -> int:
        """What the kept tables and indexes of the file hold, estimated."""
        with self._lock:
            return sum(self._sizes.values())

    def drop_oldest(self) -> int:
        """Drops the kept table or index used longest ago; the bytes it held, 0 for none."""
        with self._lock:
            if not self._sizes:
                return 0
            oldest = min(self._sizes, key=lambda part: self._used.get(part, 0.0))
            table, field = oldest
            if field:
                del self._indexes[oldest]
            else:
                del self._kept[table]
            self._used.pop(oldest, None)
            return self._sizes.pop(oldest)

    def oldest_use(self) -> float | None:
        """When the part used longest ago was used; `None` while it holds none."""
        with self._lock:
            return min((self._used.get(part, 0.0) for part in self._sizes), default=None)


def _copies(documents: Iterable[Document]) -> list[Document]:
    return [Document(document, document.doc_id) for document in documents]


def _close(path: Path) -> None:
    held = _MINE.stores.pop(path, None)
    if held is not None:
        held[0].close()


def close_connections() -> None:
    """Closes this thread's connections to documents: at its end, and before a restore's switch."""
    for path in list(_MINE.stores):
        _close(path)


def _open_files() -> list[Documents]:
    with Documents._open_lock:  # the class's own registry
        return list(Documents._open.values())


SHARE = memory_share.join(DocumentsShare(_open_files))


# ---- in a backup, and in the image ---------------------------------------------------------------


def read_tables(path: Path) -> Tables:
    """Every document of a file, as the format of a backup holds them.

    Raises:
        DocumentsError: `documents_damaged`, the file cannot be read or a document is damaged.
        FileNotFoundError: There is no such file.
    """
    path.stat()
    tables: Tables = {}
    if not database_engine.made(path):
        return tables
    with readable(path), closing(Store(path)) as store, store.transaction():
        for (table, number), value in store.documents():
            tables.setdefault(table, {})[str(number)] = decoded(value, path)
    return tables


def write_new(path: Path, tables: Tables, *, shipped: bool = False) -> None:
    """Writes documents into a new file nobody has open; a shipped one can be read without a log.

    Raises:
        DocumentsError: `documents_unwritable`, it cannot be written.
    """
    path.unlink(missing_ok=True)
    try:
        shared_file(path)
        store = _opened(path, "c")
        try:
            connection: sqlite3.Connection = store._cx
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(
                "INSERT INTO Dict (key, value) VALUES (?, ?)",
                (
                    (_key((table, int(number))), encode_json(document))
                    for table, documents in tables.items()
                    for number, document in documents.items()
                ),
            )
            first = str(secrets.randbelow(_FIRST_VERSION_MOST) + 1).encode()
            connection.execute("INSERT INTO Dict VALUES (?, ?)", (_VERSION, first))
            connection.execute("COMMIT")
            if shipped:  # the others stay as the first one to open them needs them
                connection.execute("PRAGMA journal_mode = DELETE")
        finally:
            store.close()
    except (sqlite3.Error, OSError) as error:
        raise DocumentsError("documents_unwritable", file=str(path)) from error


def _is_documents(relative: PurePosixPath) -> bool:
    return relative.parent == PurePosixPath(_FOLDER) and relative.suffix == SUFFIX


def document_bytes(document: Mapping[str, Any]) -> int:
    """About how many bytes of its file a document takes, with its entry and the one of the key."""
    return len(encode_json(document)) + _ENTRY_BYTES


def backup_name(relative: str) -> str:
    """The name a file of /config has in a backup: the documents lie there as `<group>.json`.

    Every variant writes them in one format (platform/document_format.py), so that a backup never
    depends on the store, and one from here is valid in a program of Aquarium Reef.
    """
    path = PurePosixPath(relative)
    return str(path.with_suffix(_TEXT_SUFFIX)) if _is_documents(path) else relative


def copy_into_backup(source: Path, target: Path) -> bool:
    """Writes a file of documents as text for a backup; `False` for any other file.

    Raises:
        DocumentsError: `documents_damaged`, a damaged file is never kept as if it were good.
        FileNotFoundError: The file is gone.
    """
    if not _is_documents(PurePosixPath(source.parent.name, source.name)):
        return False
    target.write_bytes(encode(read_tables(source)))
    return True


def readable_from_backup(relative: str) -> bool:
    """Whether this variant reads a file of a backup (BAK-04).

    The larger variants keep their documents as files of another kind: their backups are refused
    before anything changes, as a restore without the documents would lose them unnoticed.
    """
    path = PurePosixPath(relative)
    return path.parent != PurePosixPath(_FOLDER) or path.suffix == _TEXT_SUFFIX


def take_from_backup(folder: Path) -> None:
    """Makes the files of documents from the text of a backup, before it is switched in (BAK-04).

    Args:
        folder: The unpacked backup.

    Raises:
        DocumentsError: The text is damaged, or a file cannot be written.
    """
    for text in sorted((folder / _FOLDER).glob(f"*{_TEXT_SUFFIX}")):
        write_new(text.with_suffix(SUFFIX), decode(text.read_bytes(), text))
        text.unlink()


def keep(current: Path, restored: Path) -> bool:
    """Copies documents a restore keeps, while its switch holds every file closed (BAK-04).

    Its log may still be beside it, after a power failure, so SQLite makes the copy. A damaged file
    is left behind: what is left out of a backup can be made again.

    Returns:
        Whether it was a file of documents.
    """
    if not _is_documents(PurePosixPath(current.parent.name, current.name)):
        return False
    restored.parent.mkdir(parents=True, exist_ok=True)
    try:
        shared_file(restored)
        with (
            closing(sqlite3.connect(current)) as source,
            closing(sqlite3.connect(restored)) as copy,
        ):
            source.backup(copy)
    except sqlite3.Error:
        restored.unlink(missing_ok=True)
    return True


def build_shipped(seed: Path, *, stale: bool = False) -> None:
    """Builds the shipped documents of the image from their text in Git (DAT-03, DAT-09).

    Args:
        seed: The folder of the seeds, with `reference.json`; without it nothing is built.
        stale: Only when the file is missing or older than its text.
    """
    text, target = seed / f"reference{_TEXT_SUFFIX}", shipped_file(seed)
    if not text.exists():
        return
    if stale and target.exists() and target.stat().st_mtime_ns >= text.stat().st_mtime_ns:
        return
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(4)}")
    try:
        write_new(temporary, decode(text.read_bytes(), text), shipped=True)
        temporary.chmod(0o644)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
