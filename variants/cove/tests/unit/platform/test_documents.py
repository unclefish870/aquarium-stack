"""The program's documents in SQLite's key-value store (DAT-07): what a reader sees and keeps."""

import dbm.sqlite3
import json
import random
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from app.kernel.errors import DomainError
from app.platform import database_engine, documents, memory_share
from app.platform.config_files import ConfigFiles
from app.platform.document_format import DocumentsError, Tables, encode
from app.platform.document_record import Changeset, Delete, Operation, Put
from app.platform.document_writer import DocumentFiles
from app.platform.documents import Documents, group_file
from app.platform.memory_regulator import DOCUMENTS

GROUP = "system"


@pytest.fixture(autouse=True)
def _no_open_files() -> Iterator[None]:
    Documents.forget_all()
    yield
    Documents.forget_all()


def _files(tmp_path: Path) -> DocumentFiles:
    return DocumentFiles(tmp_path / "documents", ConfigFiles(tmp_path), tmp_path / "locks")


def _write(tmp_path: Path, tables: Tables) -> Path:
    """Sets the documents as the program does."""
    changes: list[Operation] = [
        Put(table, int(number), document)
        for table, found in tables.items()
        for number, document in found.items()
    ]
    _files(tmp_path).write_one(GROUP, Changeset(changes))
    return group_file(tmp_path / "documents", GROUP)


def test_the_store_of_python_still_has_its_connection(tmp_path: Path) -> None:
    """`Store` needs `_cx`, which Python does not promise: another Python may have none."""
    with closing(dbm.sqlite3.open(tmp_path / "probe.dbm", "c")) as store:
        store["key"] = "value"
        connection = store._cx  # type: ignore[attr-defined]  # what this test is about
        assert isinstance(connection, sqlite3.Connection)
        assert connection.isolation_level is None or connection.autocommit is True
        assert connection.execute("SELECT key, value FROM Dict").fetchall() == [(b"key", b"value")]
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)


def test_a_file_that_is_no_database_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "system.dbm"
    path.write_bytes(b"\x80 no database" * 100)
    with pytest.raises(DocumentsError) as raised:
        Documents.of(path).all("t")
    assert raised.value.message_key == "documents_damaged"


def test_a_file_whose_maker_was_killed_before_its_table_holds_no_documents(tmp_path: Path) -> None:
    """`dbm.sqlite3` sets the journal first, which already writes the file, then makes the table."""
    path = group_file(tmp_path / "documents", GROUP)
    path.parent.mkdir()
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        connection.execute("PRAGMA journal_mode = wal")
    assert path.stat().st_size > 0
    assert Documents.of(path).all("t") == []
    _write(tmp_path, {"t": {"1": {"v": 1}}})
    assert Documents.of(path).all("t") == [{"v": 1}]


@pytest.mark.parametrize("value", [b"{", b"[1, 2]", b"\xff", b"2"])
def test_a_damaged_document_is_reported_also_by_a_backup(tmp_path: Path, value: bytes) -> None:
    path = _write(tmp_path, {"t": {"1": {"v": 1}}})
    documents.close_connections()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE Dict SET value = ? WHERE key = ?", (value, b"t/1"))
    for read in (lambda: Documents.of(path).get("t", 1), lambda: Documents.of(path).all("t")):
        with pytest.raises(DocumentsError) as raised:
            read()
        assert raised.value.message_key == "documents_damaged"
    with pytest.raises(DocumentsError):
        documents.copy_into_backup(path, tmp_path / "copy.json")


def test_a_missing_or_empty_file_holds_no_documents(tmp_path: Path) -> None:
    missing, empty = tmp_path / "a.dbm", tmp_path / "b.dbm"
    empty.touch()
    for path in (missing, empty):
        found = Documents.of(path)
        assert (found.all("t"), found.get("t", 1), found.tables()) == ([], None, set())
        assert found.stored_bytes() == 0
    assert not missing.exists()
    assert empty.stat().st_size == 0


def test_a_group_is_a_lowercase_name(tmp_path: Path) -> None:
    assert group_file(tmp_path, "tool_checks").name == "tool_checks.dbm"
    for name in ("", "A", "../x", "a/b", "1a"):
        with pytest.raises(ValueError, match=r".*"):
            group_file(tmp_path, name)


def test_a_reader_sees_every_change_of_another(tmp_path: Path) -> None:
    path = _write(tmp_path, {"t": {"1": {"v": 1}, "2": {"v": 2}}, "u": {"1": {"v": 3}}})
    reader = Documents.of(path)
    assert reader is Documents.of(path)
    assert [(d.doc_id, dict(d)) for d in reader.all("t")] == [(1, {"v": 1}), (2, {"v": 2})]
    assert reader.tables() == {"t", "u"}
    _files(tmp_path).write_one(GROUP, Changeset([Put("t", 1, {"v": 9}), Delete("t", 2)]))
    assert [dict(d) for d in reader.all("t")] == [{"v": 9}]
    assert reader.get("t", 1) == {"v": 9}
    assert reader.get("t", 2) is None
    assert reader.tables() == {"t", "u"}


def test_a_table_is_never_mistaken_for_one_whose_name_begins_the_same(tmp_path: Path) -> None:
    path = _write(tmp_path, {"t": {"10": {"v": 1}}, "t_more": {"1": {"v": 2}}, "tu": {"1": {}}})
    assert [(d.doc_id, dict(d)) for d in Documents.of(path).all("t")] == [(10, {"v": 1})]


def test_a_table_is_read_again_only_after_a_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(tmp_path, {"t": {"1": {"v": 1}}})
    reader = Documents.of(path)
    reader.all("t")
    monkeypatch.setattr("app.platform.documents.decoded", lambda *_: pytest.fail("read again"))
    assert [dict(d) for d in reader.all("t")] == [{"v": 1}]
    monkeypatch.undo()
    _write(tmp_path, {"t": {"1": {"v": 2}}})
    assert [dict(d) for d in reader.all("t")] == [{"v": 2}]


def test_reading_only_what_changed_gives_the_same_as_reading_everything(tmp_path: Path) -> None:
    """Whatever is set, deleted and made anew, also once `VACUUM` numbered every entry anew."""
    chance = random.Random(4)  # noqa: S311 - the same steps in every run, no secret
    path = _write(tmp_path, {"t": {str(n): {"v": n % 5} for n in range(1, 60)}, "u": {"1": {}}})
    reader, files = Documents.of(path), _files(tmp_path)
    for step in range(200):
        changes: list[Operation] = []
        for _ in range(chance.randint(1, 4)):
            number, table = chance.randrange(1, 80), chance.choice("tttu")
            gone = chance.random() < 0.45
            document = {"v": chance.randrange(5)}
            changes.append(Delete(table, number) if gone else Put(table, number, document))
        files.write_one(GROUP, Changeset(changes))
        if step % 50 == 49:
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("VACUUM")
        if chance.random() < 0.6:
            whole = {int(n): d for n, d in documents.read_tables(path).get("t", {}).items()}
            assert {d.doc_id: dict(d) for d in reader.all("t")} == whole
            found = [d.doc_id for d in reader.equal("t", "v", 3)]
            assert found == sorted(n for n, d in whole.items() if d["v"] == 3)


def test_what_a_reader_returns_is_a_copy(tmp_path: Path) -> None:
    reader = Documents.of(_write(tmp_path, {"t": {"1": {"v": 1}}}))
    for found in (reader.all("t")[0], reader.equal("t", "v", 1)[0]):
        found["v"] = 2
    assert [dict(d) for d in reader.all("t")] == [{"v": 1}]


def test_a_file_put_in_its_place_is_read_like_a_restored_one(tmp_path: Path) -> None:
    """BAK-04: a connection to the file before would go on reading that one."""
    path = _write(tmp_path, {"t": {"1": {"v": "old"}}})
    reader = Documents.of(path)
    assert reader.all("t") == [{"v": "old"}]
    documents.close_connections()
    new = tmp_path / "new.dbm"
    documents.write_new(new, {"t": {"1": {"v": "new"}}})
    new.replace(path)
    assert reader.all("t") == [{"v": "new"}]
    assert reader.get("t", 1) == {"v": "new"}


def test_threads_read_one_instance_while_the_documents_change(tmp_path: Path) -> None:
    """Every read is the state of one moment: both documents of a write, or none."""
    path = _write(tmp_path, {"t": {"1": {"v": 0}, "2": {"v": 0}}})
    wrong: list[object] = []
    stop = threading.Event()

    def read() -> None:
        while not stop.is_set():
            found = [d["v"] for d in Documents.of(path).all("t")]
            if len(found) != 2 or found[0] != found[1]:
                wrong.append(found)
        documents.close_connections()

    threads = [threading.Thread(target=read) for _ in range(4)]
    for thread in threads:
        thread.start()
    for number in range(1, 30):
        _write(tmp_path, {"t": {"1": {"v": number}, "2": {"v": number}}})
    stop.set()
    for thread in threads:
        thread.join(10)
    assert wrong == []


def test_the_index_finds_equal_values_and_ranges_in_order(tmp_path: Path) -> None:
    sizes: list[object] = [5, 1, 3, 3, "3", None]
    found: dict[str, dict[str, object]] = {str(n): {"size": s} for n, s in enumerate(sizes, 1)}
    found |= {"7": {"other": 1}, "8": {"size": [3]}}
    reader = Documents.of(_write(tmp_path, {"t": found}))
    assert [d.doc_id for d in reader.equal("t", "size", 3)] == [3, 4]
    assert [d.doc_id for d in reader.equal("t", "size", "3")] == [5]
    assert [d.doc_id for d in reader.between("t", "size", 2, 5)] == [3, 4, 1]
    assert [d.doc_id for d in reader.between("t", "size", 3, 5, inclusive=(False, True))] == [1]
    assert [d["size"] for d in reader.ordered("t", "size")] == [1, 3, 3, 5, "3"]
    assert [d.doc_id for d in reader.ordered("t", "size", reverse=True)][:1] == [5]


def test_what_it_keeps_is_bounded_by_the_memory_regulator(tmp_path: Path) -> None:
    """CTR-16: above the budget the part used longest ago goes; a single document keeps nothing."""
    rows: Tables = {"t": {str(n): {"size": n, "text": "x" * 200} for n in range(1, 101)}}
    reader = Documents.of(_write(tmp_path, rows))
    reader.get("t", 1)
    assert documents.SHARE.current_bytes() == 0
    reader.all("t")
    table = reader.cached_bytes()
    reader.equal("t", "size", 3)
    assert reader.cached_bytes() > table > 0
    reader.all("t")  # the index was used longest ago now
    assert reader.drop_oldest() > 0
    assert reader.cached_bytes() == table
    try:
        documents.SHARE.set_limit(1)
        assert reader.cached_bytes() == 0
        assert reader.oldest_use() is None
        assert reader.drop_oldest() == 0
    finally:
        documents.SHARE.set_limit(memory_share.limit(DOCUMENTS))


def test_the_disk_gets_back_what_deleted_documents_held(tmp_path: Path) -> None:
    big = {str(n): {"text": "x" * 100_000} for n in range(1, 11)}
    path = _write(tmp_path, {"t": big})
    reader = Documents.of(path)
    before = reader.stored_bytes()
    assert before > 1_000_000
    changes = Changeset([Delete("t", n) for n in range(1, 10)])
    _files(tmp_path).write_one(GROUP, changes)
    assert reader.stored_bytes() < before / 5
    documents.close_connections()
    assert path.stat().st_size < before / 5
    assert [d.doc_id for d in reader.all("t")] == [10]


def test_the_connections_of_a_thread_that_ended_are_gone(tmp_path: Path) -> None:
    path = _write(tmp_path, {"t": {"1": {"v": 1}}})
    documents.close_connections()
    thread = threading.Thread(target=lambda: Documents.of(path).all("t"))
    thread.start()
    thread.join(10)
    with database_engine.exclusive([path.parent, path], wait=5):
        pass


# -- in a backup, and in the image -------------------------------------------------------------


def test_a_backup_holds_the_documents_as_json_and_gives_them_back(tmp_path: Path) -> None:
    """BAK-04: one format in every variant, so that a backup from here is valid in Reef."""
    tables: Tables = {"t": {"1": {"v": "ä"}, "12": {"v": [1, {"x": None}]}}, "u": {"3": {"v": 0.5}}}
    path = _write(tmp_path, tables)
    assert documents.backup_name(tmp_path, path) == "documents/system.json"
    assert documents.backup_name(tmp_path, tmp_path / "program/x.dbm") == "program/x.dbm"
    unpacked = tmp_path / "unpacked"
    (unpacked / "documents").mkdir(parents=True)
    copy = unpacked / "documents" / "system.json"
    assert documents.copy_into_backup(path, copy)
    assert not documents.copy_into_backup(tmp_path / "core.sqlite", tmp_path / "x")
    assert copy.read_bytes() == encode(tables)
    documents.take_from_backup(unpacked)
    assert [file.name for file in (unpacked / "documents").iterdir()] == ["system.dbm"]
    assert documents.read_tables(unpacked / "documents" / "system.dbm") == tables


def test_a_backup_of_a_larger_variant_is_refused(tmp_path: Path) -> None:
    """BAK-04: a program moves up only; the documents would be missing without a word."""
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "system.json").touch()
    checked: list[Path] = []
    documents.check_backup(tmp_path, checked.append)
    assert checked == [tmp_path]
    (tmp_path / "documents" / "system.other").touch()
    with pytest.raises(DomainError) as refused:
        documents.check_backup(tmp_path, checked.append)
    assert refused.value.message_key == "backup_other_variant"
    assert len(checked) == 1


def test_a_restore_keeps_documents_with_what_is_still_in_their_log(tmp_path: Path) -> None:
    current = _write(tmp_path, {"t": {"1": {"v": 1}}})
    with closing(sqlite3.connect(current)) as open_still:  # so that the log is not folded in
        open_still.execute("SELECT count(*) FROM Dict").fetchone()
        _write(tmp_path, {"t": {"2": {"v": 2}}})
        kept_out = ("web/secret_key", "documents/system.dbm")
        assert [*documents.keep(tmp_path, tmp_path / "new", kept_out)] == ["web/secret_key"]
    restored = tmp_path / "new" / "documents" / "system.dbm"
    assert documents.read_tables(restored) == {"t": {"1": {"v": 1}, "2": {"v": 2}}}
    documents.close_connections()
    current.write_bytes(b"damaged" * 1000)
    assert [*documents.keep(tmp_path, tmp_path / "again", kept_out)] == ["web/secret_key"]
    assert not (tmp_path / "again" / "documents" / "system.dbm").exists()


def test_the_shipped_documents_are_built_from_their_text(tmp_path: Path) -> None:
    seed = tmp_path / "seed"
    seed.mkdir()
    documents.build_shipped(seed)  # nothing to build
    shipped = documents.shipped_file(seed)
    assert not shipped.exists()
    text = seed / "reference.json"
    text.write_text(json.dumps({"t": {"1": {"v": 1}}}), encoding="utf-8")
    documents.build_shipped(seed, stale=True)
    assert Documents.of(shipped, shipped=True).get("t", 1) == {"v": 1}
    assert sorted(file.name for file in tmp_path.iterdir()) == ["reference.dbm", "seed"]
    built = shipped.stat().st_ino
    documents.build_shipped(seed, stale=True)
    assert shipped.stat().st_ino == built
