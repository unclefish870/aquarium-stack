"""How every process writes the program's documents itself (DAT-07).

A changeset of one file (platform/document_record.py) is one transaction: every change counts, or
none does, also after a power failure or `kill -9`. The writers of a file stand in one queue, its
lock file (platform/locks.py), and keep the documents in their place meanwhile
(platform/documents.py, `in_place`), so that a restore switches them only between two writes. A
changeset that names a version the document no longer has is refused whole: `changed_meanwhile`.

Unlike a store that is one text, only the documents a changeset names are read and written, so a
write takes as long with ten documents as with ten thousand.
"""

import contextlib
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from app.kernel.errors import ChangedMeanwhileError
from app.platform import database_engine, locks
from app.platform.config_files import LARGE, ConfigFiles
from app.platform.document_format import DocumentsError, Tables
from app.platform.document_record import Changeset, Write
from app.platform.documents import (
    Documents,
    Key,
    Store,
    decoded,
    group_file,
    in_place,
    is_damaged,
    read_tables,
    readable,
)
from app.platform.files import encode_json


class DocumentFiles:
    """The code that writes the documents, in every process.

    Args:
        folder: The documents' folder, `AppPaths.documents`.
        config: The writer of the config volume.
        locks: The lock folder, `AppPaths.locks`.
    """

    def __init__(self, folder: Path, config: ConfigFiles, locks: Path) -> None:
        self._folder = folder
        self._config = config
        self._locks = locks

    def write(
        self, group: str, changesets: Sequence[Changeset]
    ) -> list[ChangedMeanwhileError | None]:
        """Applies changesets to a group's file in one transaction, in their turn.

        Returns:
            For each changeset `None`, or why it was left out: a document it names has another
            version (document_record.py).

        Raises:
            DocumentsError: `documents_damaged`, the file is damaged; `documents_unwritable`,
                it cannot be written.
            AdapterError: `config_volume_full` and other errors of the writer of /config.
        """
        path = group_file(self._folder, group)
        with (
            locks.held(self._locks / f"{path.name}.lock"),
            _in_place(self._folder),
            contextlib.ExitStack() as opened,
        ):
            store = None
            if database_engine.made(path):
                with readable(path):
                    store = Store(path)
                    opened.callback(store.close)
            before = _named(store, path, changesets)
            tables: Tables = {}
            for (table, number), value in before.items():
                if value is not None:
                    tables.setdefault(table, {})[str(number)] = decoded(value, path)
            refused = [_applied(changes, tables) for changes in changesets]
            changed: dict[Key, bytes | None] = {}
            for key, value in before.items():
                document = tables.get(key[0], {}).get(str(key[1]))
                after = None if document is None else encode_json(document)
                if after != value:
                    changed[key] = after
            if changed:
                self._change(path, store, changed)
        return refused

    def _change(self, path: Path, store: Store | None, changed: Mapping[Key, bytes | None]) -> None:
        size = sum(len(value) for value in changed.values() if value)
        if size >= LARGE:  # the reserve of /config is the databases', as for any large write
            self._config.ensure_space(size)
        try:
            if store is not None:
                store.change(changed)
                store.shrink()
                return
            self._config.make_folder(self._config.relative(path.parent))
            with contextlib.closing(Store(path, create=True)) as made:
                made.change(changed)
        except (sqlite3.Error, OSError) as error:
            raise DocumentsError("documents_unwritable", file=str(path)) from error

    def discard_damaged(self, group: str) -> None:
        """Removes a group's file when it is damaged, for documents that can be made again.

        Under the locks of a write, and only while it is damaged: another process may have written
        it anew meanwhile, and a restore may be replacing the documents. Nobody may have it open:
        the last one to close it would remove the log of the new file. It does not wait for that,
        since a request that writes holds everyone's turn meanwhile: each thread of this process
        closes its connection at its next use of a document and opens this file no more, and a
        later call removes it.

        Raises:
            DocumentsError: The file cannot be read now, but nothing says it is damaged.
            AdapterError: `database_in_use`, somebody still has the damaged file open.
        """
        path = group_file(self._folder, group)
        with locks.held(self._locks / f"{path.name}.lock"), _in_place(self._folder):
            try:
                read_tables(path)
            except FileNotFoundError:
                return
            except DocumentsError as error:
                if not is_damaged(error):
                    raise
                self._remove(path)

    def _remove(self, path: Path) -> None:
        Documents.of(path).give_up()
        Documents.let_go()
        with database_engine.exclusive([path], wait=0):
            for ending in ("", "-wal", "-shm", "-journal"):
                self._config.remove(self._config.relative(path.with_name(path.name + ending)))

    def write_one(self, group: str, changes: Changeset) -> None:
        """Applies one changeset (`Write`).

        Raises:
            ChangedMeanwhileError: A document it names has another version.
        """
        refused = self.write(group, [changes])[0]
        if refused is not None:
            raise refused


def _named(
    store: Store | None, path: Path, changesets: Sequence[Changeset]
) -> dict[Key, bytes | None]:
    """The documents the changes name, as they are stored now; `None` for a missing one."""
    keys = {(change.table, change.doc_id) for changes in changesets for change in changes.record}
    if store is None:
        return dict.fromkeys(keys)
    with readable(path), store.transaction():
        return {key: store.document(key) for key in keys}


def _applied(changes: Changeset, tables: Tables) -> ChangedMeanwhileError | None:
    try:
        changes.execute(tables)
    except ChangedMeanwhileError as error:
        return error
    return None


@contextlib.contextmanager
def _in_place(folder: Path) -> Iterator[None]:
    """`in_place`; that its locks cannot be taken is an error of the write."""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(in_place(folder))
        except (sqlite3.Error, OSError) as error:
            raise DocumentsError("documents_unwritable", file=str(folder)) from error
        yield


def switch_guards(folder: Path, locks: Path) -> tuple[tuple[Path, ...], tuple[Path, ...]]:  # noqa: ARG001 - as in every variant
    """What a restore's switch holds so that nobody reads or writes a document (BAK-04).

    Returns:
        What it holds closed like a database, here the folder of the documents
        (platform/documents.py, `in_place`), and the lock files it takes alone, here none.
    """
    return (folder,), ()


def writer_of(environ: Mapping[str, str], files: DocumentFiles) -> Write:  # noqa: ARG001 - as in every variant
    """How this process writes documents: itself."""
    return files.write_one
