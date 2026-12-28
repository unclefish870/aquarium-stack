"""SQLite for what the ORM does not do (DAT-03, DAT-11, DAT-14), building block `program-db`.

Django's ORM keeps the program's data (platform/django_setup.py); its migrations make the schema.
This module stays for raw SQL without Django: `serve`'s own events (it loads no Django) and
the seeds of the reference database, which `scripts/reference.py dump` writes from its tables.
Each connection here is short-lived and used by one thread.

Every database the program writes is opened through the database engine
(platform/database_engine.py), which says how several processes and threads write it. A
transaction that lost against another writer is run again whole (`attempts` in
platform/database_transactions.py); when the last connection closes, an ordinary SQLite file
remains.
"""

import os
import sqlite3
import stat
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from app.platform import database_engine
from app.platform.config_files import ConfigFiles
from app.platform.database_transactions import (
    RETRY_SECONDS,
    Attempt,
    DatabaseBusyError,
    DatabaseError,
    LostTurn,
    attempts,
    is_busy,
    of_the_record,
    run_again,
)
from app.platform.files import write_csv
from app.platform.meter import Meter, labels, measured

__all__ = [
    "RETRY_SECONDS",
    "Attempt",
    "Database",
    "DatabaseBusyError",
    "DatabaseError",
    "LostTurn",
    "attempts",
    "dump_tables",
    "is_busy",
    "of_the_record",
    "read_only_uri",
    "reading",
    "run_again",
    "shared_file",
]

# How long a connection waits for a lock of SQLite, such as a schema change, before it fails.
_BUSY_TIMEOUT_MS = 30_000


def reading(path: Path, *, timeout: float = _BUSY_TIMEOUT_MS / 1000) -> sqlite3.Connection:
    """A connection to read a database the program writes, through its engine (DAT-11).

    While any process has the database open, commits may still be in a log next to the file. The
    file is never created: callers check that it exists. Close it after use.

    Raises:
        sqlite3.Error: SQLite cannot open it.
        ConfigError: The database engine cannot be used.
    """
    database_engine.load()
    with database_engine.opening(path):
        return database_engine.connect(path, created=True, timeout=timeout)


def read_only_uri(path: Path) -> str:
    """The URI of a database the program only reads, plain SQLite: the reference database."""
    return path.as_uri() + "?mode=ro&immutable=1"


class Database:
    """One SQLite database file, for raw SQL without Django.

    Args:
        path: The database file.
        locks: The folder of lock files; migrations of processes sharing the volume run one at a
            time (`migration_lock`).
        reference: The reference database, attached read-only as `reference` (DAT-03).
        plain: Plain SQLite, read-only and without the database engine, for a database the program
            only reads, such as the reference database.
        waits: Counts the write transactions, their time to commit and their lost tries, for
            `/metrics` (LOG-13); `None` counts nothing.
    """

    def __init__(
        self,
        path: Path,
        locks: Path,
        *,
        reference: Path | None = None,
        plain: bool = False,
        waits: Meter | None = None,
    ) -> None:
        self.path = path
        self._locks = locks
        self._reference = reference
        self._plain = plain
        self._waits = waits
        self._shared = False
        self._opened = False

    @property
    def migration_lock(self) -> Path:
        """The lock file migrations, and loads of shipped information, hold (DAT-15)."""
        return self._locks / f"{self.path.name}.migrate.lock"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Opens a connection in autocommit mode; use `transactions` to change data.

        Returns:
            A context with the connection, closed afterward.

        Raises:
            DatabaseError: SQLite fails while the block runs, or the engine cannot be used.
        """
        with self._translated():
            connection = self._open()
            try:
                connection.execute("PRAGMA foreign_keys = ON")
                if not self._plain:
                    database_engine.prepare(connection)
                if self._reference is not None:
                    attached = read_only_uri(self._reference)
                    connection.execute("ATTACH DATABASE ? AS reference", (attached,))
                yield connection
            finally:
                connection.close()

    def _open(self) -> sqlite3.Connection:
        timeout = _BUSY_TIMEOUT_MS / 1000
        if self._plain:
            plain = read_only_uri(self.path)
            return sqlite3.connect(plain, uri=True, autocommit=True, timeout=timeout)
        database_engine.load()
        with database_engine.opening(self.path):
            if not self._opened:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                database_engine.check_beside(self.path)
            if not self._shared:  # once per process
                shared_file(self.path)
                self._shared = True
            connection = database_engine.connect(
                self.path, created=self._opened, timeout=timeout, autocommit=True
            )
        self._opened = True
        return connection

    def transactions(self, *, measured: bool = True) -> Iterator[Attempt[sqlite3.Connection]]:
        """The tries of one write transaction, until one commits (`attempts`).

        Used as `for attempt in database.transactions(): with attempt as connection: ...`; on
        an error that is no conflict everything is rolled back and the error raised.

        Args:
            measured: Count the transaction for `/metrics` (LOG-13); off for writing the counts.

        Raises:
            DatabaseError: SQLite fails while the block runs.
            DatabaseBusyError: The transaction lost for `RETRY_SECONDS`.
        """
        counted = measured and self._waits is not None
        yield from attempts(
            lambda: self._transaction(counted=counted),
            self.path,
            retried=self._retried if counted else None,
        )

    @contextmanager
    def _transaction(self, *, counted: bool) -> Iterator[sqlite3.Connection]:
        with self.connect() as connection:
            begun = time.monotonic()  # the wait for the turn counts, opening the file does not
            with self._begun(connection):
                yield connection
            if counted:
                self._count("sqlite_commit", (time.monotonic() - begun) * 1000)

    @contextmanager
    def _begun(self, connection: sqlite3.Connection) -> Iterator[None]:
        """One transaction from its turn to its commit."""
        with database_engine.turn(self.path) as begin:
            connection.execute(begin)
            try:
                yield
            except BaseException:
                # Some errors, a full disk for example, end the transaction already.
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            try:
                connection.execute("COMMIT")
            except BaseException:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise

    def _retried(self, ms: float) -> None:
        self._count("sqlite_retry", ms)

    def _count(self, name: str, ms: float) -> None:
        if self._waits is not None and measured():
            self._waits.add(name, labels(database=self.path.stem), ms)

    def optimize(self) -> None:
        """Brings SQLite's statistics up to date (`PRAGMA optimize`, DAT-14).

        The warm connections of Django never do it themselves; the worker process calls it at
        intervals. A database that does not exist yet is left alone.

        Raises:
            DatabaseError: SQLite fails, also after running it again for `RETRY_SECONDS`.
        """
        if self._plain or not self.path.exists():
            return
        # `main` only: the attached reference database is read-only.
        with self.connect() as connection, database_engine.turn(self.path):
            run_again(lambda: connection.execute("PRAGMA main.optimize"), self.path)

    def tables(self, schema: str = "main") -> tuple[str, ...]:
        """Returns the names of the tables of the database or of the attached reference database.

        Args:
            schema: `main`, or `reference` for the attached one.

        Returns:
            The table names in alphabetical order, SQLite's own tables left out.
        """
        with self.connect() as connection:
            return _tables(connection, schema)

    def rows(self, table: str, schema: str = "main") -> Iterator[tuple[object, ...]]:
        """Returns a table as rows, the column names first, sorted by its primary key (DAT-06).

        Args:
            table: The table, one of `tables(schema)`.
            schema: `main` or `reference`.

        Returns:
            The rows as they are read, so that a large table is streamed (DAT-08).
        """
        with self.connect() as connection:
            cursor = _sorted_rows(connection, table, schema)
            yield tuple(column[0] for column in cursor.description)
            yield from cursor

    def count(self, table: str, schema: str = "main") -> int:
        """Returns the number of rows of a table.

        Args:
            table: The table, one of `tables(schema)`.
            schema: `main` or `reference`.
        """
        name = f"{_identifier(schema)}.{_identifier(table)}"
        with self.connect() as connection:
            return int(connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0])  # noqa: S608 - names quoted by `_identifier`

    @contextmanager
    def _translated(self) -> Iterator[None]:
        try:
            yield
        except sqlite3.Error as error:
            raise DatabaseError(
                "database_failed", file=str(self.path), detail=str(error)
            ) from error


def shared_file(path: Path) -> None:
    """Lets every user ID of group 0 write a database, before SQLite opens it (CTR-13, SEC-10).

    SQLite creates a new database with 0644 under the umask, so 0640: another user ID of group 0
    could read it but not write, and the files next to it get the same mode, as do those of the
    database engine in memory. A new file is
    created empty with 0660 instead, which SQLite takes as an empty database; files of this user
    from an older version get 0660. Also for Django's database.
    """
    try:
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o660)
    except FileExistsError:
        pass
    except OSError:
        return  # a read-only volume: SQLite reports it in its own words
    else:
        os.close(descriptor)
        return
    for file in (path, *path.parent.glob(path.name + "-*")):
        try:
            info = file.stat()
            if info.st_uid == os.geteuid() and info.st_mode & 0o060 != 0o060:  # noqa: PLR2004 - the group's read and write bits
                file.chmod(stat.S_IMODE(info.st_mode) | 0o060)
        except OSError:
            continue


def _identifier(name: str) -> str:
    """Quotes a table or schema name; names never come from user input, quoting keeps SQL valid."""
    return '"' + name.replace('"', '""') + '"'


def dump_tables(
    database: Database,
    targets: Sequence[tuple[str, ConfigFiles]],
    leave_out: frozenset[str] = frozenset(),
) -> dict[tuple[str, str], int]:
    """Writes every table as `<table>.csv`, sorted by primary key (DAT-09, FMT-08).

    All tables are read in one read transaction, so that they show the same moment, also while
    a job writes.

    Args:
        database: The database.
        targets: Per schema, `main` or the attached `reference`, the writer of the folder its
            files go to; files of the same name are replaced.
        leave_out: Tables not written, such as Django's record of its migrations.

    Returns:
        The number of rows per schema and table.
    """
    counts = {}
    with database.connect() as connection:
        connection.execute("BEGIN")
        try:
            pairs = [
                (schema, folder, t)
                for schema, folder in targets
                for t in _tables(connection, schema)
                if t not in leave_out
            ]
            for schema, folder, table in pairs:
                counts[schema, table] = _dump_table(connection, schema, table, folder)
        finally:
            connection.execute("ROLLBACK")
    return counts


def _dump_table(
    connection: sqlite3.Connection, schema: str, table: str, folder: ConfigFiles
) -> int:
    """Writes one table as `<table>.csv` into the folder; returns its number of rows."""
    cursor = _sorted_rows(connection, table, schema)
    header = [str(column[0]) for column in cursor.description]
    with folder.writing(f"{table}.csv") as file:
        return write_csv(file, header, cursor)


def _tables(connection: sqlite3.Connection, schema: str) -> tuple[str, ...]:
    query = (
        f"SELECT name FROM {_identifier(schema)}.sqlite_schema "  # noqa: S608 - checked name
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return tuple(row[0] for row in connection.execute(query))


def _sorted_rows(connection: sqlite3.Connection, table: str, schema: str) -> sqlite3.Cursor:
    """The rows of a table, sorted by its primary key, or by rowid without one."""
    info = connection.execute(
        f"PRAGMA {_identifier(schema)}.table_info({_identifier(table)})"
    ).fetchall()
    keys = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5] > 0]
    order = ", ".join(_identifier(key) for key in keys) or "rowid"
    name = f"{_identifier(schema)}.{_identifier(table)}"
    return connection.execute(f"SELECT * FROM {name} ORDER BY {order}")  # noqa: S608 - names quoted by `_identifier`
