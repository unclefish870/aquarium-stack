"""Every process writes the program's documents itself (DAT-07), one after the other per file."""

import os
import signal
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.kernel.errors import AdapterError, ChangedMeanwhileError
from app.platform import database_engine, locks
from app.platform.config_files import ConfigFiles
from app.platform.document_format import DocumentsError
from app.platform.document_record import Changeset, Delete, Put
from app.platform.document_writer import DocumentFiles, switch_guards, writer_of
from app.platform.documents import Documents, group_file, read_tables
from conftest import ROOT


@pytest.fixture
def files(tmp_path: Path) -> DocumentFiles:
    return DocumentFiles(tmp_path / "documents", ConfigFiles(tmp_path), tmp_path / "locks")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "documents"


@pytest.fixture(autouse=True)
def _no_open_files() -> Iterator[None]:
    Documents.forget_all()
    yield
    Documents.forget_all()


def test_a_changeset_counts_whole_and_others_beside_it(files: DocumentFiles, folder: Path) -> None:
    files.write_one("system", Changeset([Put("t", 1, {"v": 1}), Put("u", 1, {"version": 4})]))
    conflicting = Changeset([Put("t", 1, {"v": 2}), Put("u", 1, {"version": 5}, 3)])
    refused = files.write("system", [conflicting, Changeset([Delete("t", 1), Put("t", 2, {})])])
    assert isinstance(refused[0], ChangedMeanwhileError)
    assert refused[1] is None
    assert read_tables(group_file(folder, "system")) == {"t": {"2": {}}, "u": {"1": {"version": 4}}}
    with pytest.raises(ChangedMeanwhileError):
        files.write_one("system", conflicting)


def test_a_change_that_changes_nothing_writes_nothing(files: DocumentFiles, folder: Path) -> None:
    files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
    reader = Documents.of(group_file(folder, "system"))
    reader.all("t")
    before = reader._version
    files.write_one("system", Changeset([Put("t", 1, {"v": 1}), Delete("t", 2)]))
    reader.all("t")
    assert reader._version == before


def test_a_write_waits_for_the_files_lock(files: DocumentFiles, tmp_path: Path) -> None:
    done: list[bool] = []

    def write() -> None:
        files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
        done.append(True)

    with locks.held(tmp_path / "locks" / "system.dbm.lock"):
        thread = threading.Thread(target=write)
        thread.start()
        thread.join(0.2)
        assert done == []
        files.write_one("other", Changeset([Put("t", 1, {"v": 1})]))  # each file has its own
    thread.join(10)
    assert done == [True]


def test_no_document_is_written_or_read_while_a_restore_switches(
    files: DocumentFiles, folder: Path, tmp_path: Path
) -> None:
    """BAK-04: also not one whose file is in neither state, before or after the switch."""
    closed, held = switch_guards(folder, tmp_path / "locks")
    assert held == ()
    threads = [
        threading.Thread(target=files.write_one, args=("new", Changeset([Put("t", 1, {"v": 1})]))),
        threading.Thread(target=lambda: Documents.of(group_file(folder, "new")).all("t")),
    ]
    files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
    with database_engine.exclusive(closed, wait=5):
        threads[0].start()
        threads[0].join(0.2)
        assert threads[0].is_alive()
        assert not group_file(folder, "new").exists()
    threads[0].join(10)
    threads[1].start()
    threads[1].join(10)
    assert group_file(folder, "new").exists()


def test_an_open_document_file_holds_the_switch(files: DocumentFiles, folder: Path) -> None:
    files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
    Documents.of(group_file(folder, "system")).get("t", 1)  # its connection stays open
    with pytest.raises(AdapterError), database_engine.exclusive([folder], wait=0.1):
        pass
    Documents.forget_all()
    with database_engine.exclusive([folder], wait=0):
        pass


def test_a_damaged_file_is_never_overwritten_but_can_be_discarded(
    files: DocumentFiles, folder: Path
) -> None:
    folder.mkdir()
    path = group_file(folder, "system")
    path.write_bytes(b"\x80 no database" * 100)
    with pytest.raises(DocumentsError) as raised:
        files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
    assert raised.value.message_key == "documents_damaged"
    assert path.read_bytes().startswith(b"\x80 no database")
    files.discard_damaged("system")
    assert not path.exists()
    files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))
    files.discard_damaged("system")  # sound now: it stays
    assert path.exists()


def test_an_unwritable_folder_is_reported(tmp_path: Path) -> None:
    (tmp_path / "documents").write_text("a file")
    files = DocumentFiles(tmp_path / "documents", ConfigFiles(tmp_path), tmp_path / "locks")
    with pytest.raises((DocumentsError, AdapterError)):
        files.write_one("system", Changeset([Put("t", 1, {"v": 1})]))


def test_every_process_writes_itself(files: DocumentFiles) -> None:
    assert writer_of({}, files) == files.write_one


# Sets pairs of documents, one in each table, and says each number once its write returned.
_WRITER = """
import sys
from pathlib import Path
sys.path.insert(0, "src")
from app.platform.config_files import ConfigFiles
from app.platform.document_record import Changeset, Put
from app.platform.document_writer import DocumentFiles

root, first = Path(sys.argv[1]), int(sys.argv[2])
files = DocumentFiles(root / "documents", ConfigFiles(root), root / "locks")
for n in range(first, first + 1_000_000):
    text = "x" * 3000
    files.write_one("crash", Changeset([Put("a", n, {"text": text}), Put("b", n, {"n": n})]))
    print(n, flush=True)
"""


def _writer(root: Path, number: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - the test's own code
        [sys.executable, "-c", _WRITER, str(root), str(1 + number * 1_000_000)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
    )


@pytest.mark.texts
def test_a_writer_killed_in_the_middle_loses_no_document(tmp_path: Path, folder: Path) -> None:
    """DAT-07, DAT-14: `kill -9` while three processes write one file, again and again."""
    writers = [_writer(tmp_path, n) for n in range(3)]
    said: set[int] = set()
    try:
        for number in range(3, 8):
            victim = writers.pop(0)
            assert victim.stdout is not None
            said.update(int(victim.stdout.readline()) for _ in range(5))
            os.kill(victim.pid, signal.SIGKILL)
            said.update(int(line) for line in victim.stdout if line.endswith(b"\n"))
            victim.wait(10)
            victim.stdout.close()
            writers.append(_writer(tmp_path, number))
    finally:
        for writer in writers:
            writer.kill()
            writer.communicate()
    tables = read_tables(group_file(folder, "crash"))
    assert tables["a"].keys() == tables["b"].keys()  # both documents of a change, or none
    assert said <= {int(n) for n in tables["a"]}  # what was said was there
