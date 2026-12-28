"""SQLite with one writer at a time (DAT-11): who opens, who writes, who switches, who is killed."""

import contextlib
import errno
import fcntl
import gc
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from functools import partial
from pathlib import Path

import pytest

from app.kernel.errors import AdapterError, ConfigError
from app.platform import database_engine
from app.platform.database import Database, DatabaseError, reading
from conftest import ROOT
from databases import written


@pytest.fixture(autouse=True)
def _loaded() -> None:
    database_engine.load()


def test_a_sqlite_that_is_too_old_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_engine.check(tmp_path / "targets.toml")
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 51, 2))
    with pytest.raises(ConfigError) as refused:
        database_engine.check(tmp_path / "targets.toml")
    assert refused.value.message_key == "sqlite_too_old"


def test_the_lock_files_lie_in_a_folder_of_the_group(tmp_path: Path) -> None:
    """Every user ID of the group takes the same locks (CTR-13)."""
    assert stat.S_IMODE(database_engine.SIDECARS.stat().st_mode) == 0o770
    path = _database(tmp_path)
    with closing(reading(path)):
        for suffix in ("opening", "users"):
            file = database_engine.sidecar(path, suffix)
            assert stat.S_IMODE(file.stat().st_mode) == 0o660


def _database(folder: Path, rows: int = 1) -> Path:
    """A plain database with `rows` rows, as a backup's copy is."""
    path = folder / "core.sqlite"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE t (x)")
        connection.executemany("INSERT INTO t VALUES (?)", [(n,) for n in range(rows)])
    return path


def test_a_folder_of_another_user_and_group_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "shared"
    monkeypatch.setattr(database_engine, "SIDECARS", folder)
    database_engine.load()
    info = folder.stat()
    monkeypatch.setattr(os, "geteuid", lambda: info.st_uid + 1)
    monkeypatch.setattr(os, "getegid", lambda: info.st_gid + 1)
    monkeypatch.setattr(os, "getgroups", lambda: [info.st_gid + 1])
    with pytest.raises(ConfigError) as refused:
        database_engine.load()
    assert refused.value.message_key == "database_folder_foreign"
    monkeypatch.setattr(os, "getgroups", lambda: [info.st_gid])
    database_engine.load()  # another user ID of the group


def test_a_connection_has_the_pragmas_of_the_program(tmp_path: Path) -> None:
    path = _database(tmp_path)
    with Database(path, tmp_path / "locks").connect() as connection:
        found = {
            name: connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in ("journal_mode", "synchronous", "cache_size", "journal_size_limit")
        }
    assert found == {
        "journal_mode": "wal",
        "synchronous": 2,  # FULL: on the disk when the commit returns
        "cache_size": -2048,
        "journal_size_limit": 16 * 1024 * 1024,
    }


def test_the_switch_waits_for_every_connection_also_of_another_thread(tmp_path: Path) -> None:
    """BAK-04, DAT-11: an open connection anywhere in the process holds the database."""
    path = _database(tmp_path)
    connection = reading(path)
    with pytest.raises(AdapterError) as refused, database_engine.exclusive([path], wait=0.2):
        pass
    assert refused.value.message_key == "database_in_use"
    with database_engine.exclusive([path], wait=5, again=connection.close):
        pass


def test_a_forgotten_connection_gives_its_lock_back(tmp_path: Path) -> None:
    path = _database(tmp_path)
    connection = reading(path)
    with pytest.warns(ResourceWarning, match="unclosed database"):
        del connection
        gc.collect()  # its cache of statements refers back to it
    with database_engine.exclusive([path], wait=0):
        pass


def _wait_until(true: Callable[[], bool], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not true():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


# A process that opens the database as the program does, adds a row and says how many there are.
_OPENER = """
import sys
from contextlib import closing
from pathlib import Path
sys.path.insert(0, "src")
from app.platform import database_engine
from app.platform.database import Database, reading

how, path = sys.argv[1], Path(sys.argv[2])
if how == "reading":
    opened = closing(reading(path))
else:
    opened = Database(path, path.with_name("locks")).connect()
with opened as connection:
    connection.isolation_level = None
    for statement in ("CREATE TABLE IF NOT EXISTS t (x)", "INSERT INTO t VALUES (100)"):
        with database_engine.turn(path):
            connection.execute(statement)
    print(connection.execute("SELECT count(*) FROM t").fetchone()[0])
"""


def _opener(how: str, path: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - the test's own code
        [sys.executable, "-c", _OPENER, how, str(path)], cwd=ROOT, stdout=subprocess.PIPE
    )


def _waits_for_a_lock(process: subprocess.Popen[bytes]) -> bool:
    """Whether the process waits for a lock that another one holds (`->` in proc_locks(5))."""
    locks = [line.split() for line in Path("/proc/locks").read_text("ascii").splitlines()]
    return any(lock[1] == "->" and lock[5] == str(process.pid) for lock in locks)


@pytest.mark.texts
@pytest.mark.parametrize("how", ["reading", "database"])
def test_a_process_that_opens_during_the_switch_works_with_the_file_now_in_place(
    tmp_path: Path, how: str
) -> None:
    """BAK-04: it waits before it opens the file. One that opened the old file first would, as the
    last one to close it, remove the log of the new one."""
    path = _database(tmp_path)
    (tmp_path / "staged").mkdir()
    switched = _database(tmp_path / "staged", 5000)
    with database_engine.exclusive([path], wait=1):
        opener = _opener(how, path)
        assert _wait_until(lambda: _waits_for_a_lock(opener), 30)
        switched.replace(path)
    out, _ = opener.communicate(timeout=30)
    assert out == b"5001\n"
    assert _sound(path) == 5001


def _sound(path: Path) -> int:
    """How many rows a sound database has, read by plain SQLite."""
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        return int(connection.execute("SELECT count(*) FROM t").fetchone()[0])


def test_the_switch_waits_for_a_process_that_opens_the_database(tmp_path: Path) -> None:
    path = _database(tmp_path)
    with database_engine.opening(path):
        pass  # the first one, alone
    with (
        database_engine.opening(path),
        database_engine.opening(path),  # any number at the same time
        pytest.raises(AdapterError) as refused,
        database_engine.exclusive([path], wait=0.2),
    ):
        pass
    assert refused.value.message_key == "database_in_use"
    with database_engine.exclusive([path], wait=0):
        pass


@pytest.mark.texts
def test_the_switch_holds_no_database_while_it_waits_for_another(tmp_path: Path) -> None:
    """BAK-04: a process with one of them open may need another connection to come to its end."""
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    free, used = _database(tmp_path / "a"), _database(tmp_path / "b")
    connection = reading(used)
    seen: list[bytes] = []

    def both() -> None:
        openers = [_opener("reading", path) for path in (free, used)]
        seen.extend(opener.communicate(timeout=30)[0] for opener in openers)
        connection.close()

    with database_engine.exclusive([free, used], wait=30, again=both):
        assert seen == [b"2\n", b"2\n"]


def _said_by_six(how: str, path: Path, held: contextlib.AbstractContextManager[None]) -> list[int]:
    """What six processes say that wait for the lock and open the database when it is let go."""
    openers: list[subprocess.Popen[bytes]] = []
    try:
        with held:
            openers.extend(_opener(how, path) for _ in range(6))
            assert _wait_until(lambda: all(map(_waits_for_a_lock, openers)), 60)
        return sorted(int(opener.communicate(timeout=60)[0]) for opener in openers)
    finally:
        for opener in openers:
            opener.kill()


@pytest.mark.texts
@pytest.mark.parametrize("how", ["reading", "database"])
def test_several_processes_open_a_restored_database_at_once(tmp_path: Path, how: str) -> None:
    """BAK-04, DAT-11: a backup's copy is not in WAL mode. The first process that opens it switches
    it, which SQLite refuses to a second one at the same time as locked, whatever its timeout.
    """
    path = _database(tmp_path)
    (tmp_path / "staged").mkdir()
    staged = _database(tmp_path / "staged")

    @contextlib.contextmanager
    def restored() -> Iterator[None]:
        with database_engine.exclusive([path], wait=1):
            yield
            staged.replace(path)

    assert _said_by_six(how, path, restored())[-1] == 7


@pytest.mark.texts
def test_the_first_process_opens_a_restored_database_alone(tmp_path: Path) -> None:
    """BAK-04, DAT-11: only the first one; afterward any number opens it at the same time."""
    path = _database(tmp_path)
    with database_engine.opening(path):
        opener = _opener("database", path)
        assert _wait_until(partial(_waits_for_a_lock, opener), 30)
    opener.communicate(timeout=30)
    with database_engine.opening(path), database_engine.opening(path):
        pass


@pytest.mark.texts
def test_a_new_database_is_made_by_one_process_at_a_time(tmp_path: Path) -> None:
    path = tmp_path / "core.sqlite"
    assert _said_by_six("database", path, database_engine.opening(path))[-1] == 6


def test_a_log_without_its_database_is_never_taken_for_a_new_one(tmp_path: Path) -> None:
    path = tmp_path / "core.sqlite"
    path.with_name("core.sqlite-wal").write_bytes(b"commits")
    with pytest.raises(DatabaseError) as refused, Database(path, tmp_path / "locks").connect():
        pass
    assert refused.value.message_key == "database_stray_files"
    assert not path.exists()


def test_the_header_of_an_open_database_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The kernel would take SQLite's own locks on the file from this process."""
    path, other = _database(tmp_path), tmp_path / "other"
    other.write_bytes(b"no database")
    assert database_engine.is_database(path)
    assert not database_engine.is_database(other)
    with closing(reading(path)):

        def refuse(*_: object, **__: object) -> None:
            raise AssertionError("the file was opened")

        with monkeypatch.context() as patched:
            patched.setattr(Path, "open", refuse)
            assert database_engine.is_database(path)
    path.write_bytes(b"no database any more" * 100)  # damaged since: a restore replaces it
    assert not database_engine.is_database(path)


def test_a_lock_that_cannot_be_made_refuses_the_database(tmp_path: Path) -> None:
    """An opener sees what SQLite would say, the switch an error of the program."""
    path = _database(tmp_path)
    lock = database_engine.sidecar(path, "opening", tmp_path)
    lock.mkdir()
    with (
        pytest.raises(sqlite3.OperationalError, match=r"unable to open .*: Is a directory"),
        database_engine.opening(path, tmp_path),
    ):
        pass
    tmp_path.chmod(0o770)
    with (
        pytest.raises(AdapterError) as refused,
        database_engine.exclusive([path], wait=0, folder=tmp_path),
    ):
        pass
    assert refused.value.message_key == "lock_failed"
    assert refused.value.params == {"file": str(lock), "detail": "Is a directory"}


def _open_files(folder: Path) -> list[str]:
    """The files below the folder that this process has open."""
    found = []
    for entry in Path("/proc/self/fd").iterdir():
        with contextlib.suppress(FileNotFoundError):  # the one that reads the list
            found.append(str(entry.readlink()))
    return [file for file in found if file.startswith(f"{folder}/")]


@pytest.mark.parametrize("error", [OSError(errno.ENOLCK, "no lock left"), KeyboardInterrupt()])
def test_a_lock_that_fails_lets_the_others_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """BAK-04: one left behind would keep the database closed until the process ends."""
    path = _database(tmp_path)
    tmp_path.chmod(0o770)
    calls = 0

    def flock(_fd: int, _how: int) -> None:
        nonlocal calls
        calls += 1
        if calls % 2 == 0:  # the second lock of each
            raise error

    monkeypatch.setattr(fcntl, "flock", flock)
    with (
        pytest.raises((sqlite3.OperationalError, KeyboardInterrupt)),
        database_engine.opening(path, tmp_path),
    ):
        pass
    with (
        pytest.raises((AdapterError, KeyboardInterrupt)),
        database_engine.exclusive([path], wait=0, folder=tmp_path),
    ):
        pass
    assert calls == 4
    assert _open_files(tmp_path) == []


def test_writers_of_many_threads_lose_nothing_and_none_is_refused(tmp_path: Path) -> None:
    """DAT-11: each reads a number and writes the next one: only a turn makes that safe."""
    database = Database(_database(tmp_path), tmp_path / "locks")
    with written(database) as connection:
        connection.execute("UPDATE t SET x = 0")

    def add() -> None:
        for _ in range(10):
            for attempt in database.transactions():
                with attempt as connection:
                    now = connection.execute("SELECT x FROM t").fetchone()[0]
                    connection.execute("UPDATE t SET x = ?", (now + 1,))

    threads = [threading.Thread(target=add) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    with closing(reading(database.path)) as connection:
        assert connection.execute("SELECT x FROM t").fetchone() == (80,)


# Writes pairs of rows, one in each table, and says each number once its commit returned.
_WRITER = """
import sys
from pathlib import Path
sys.path.insert(0, "src")
from app.platform.database import Database

path, first = Path(sys.argv[1]), int(sys.argv[2])
database = Database(path, path.with_name("locks"))
for number in range(first, first + 1_000_000):
    for attempt in database.transactions():
        with attempt as connection:
            connection.execute("INSERT INTO a VALUES (?, zeroblob(3000))", (number,))
            connection.execute("INSERT INTO b VALUES (?)", (number,))
    print(number, flush=True)
"""


@pytest.mark.texts
def test_a_writer_killed_in_the_middle_loses_no_commit_and_holds_up_nobody(tmp_path: Path) -> None:
    """DAT-11, DAT-14: `kill -9` while three processes write; again and again on one database."""
    path = tmp_path / "core.sqlite"
    with written(Database(path, tmp_path / "locks")) as connection:
        connection.execute("CREATE TABLE a (n INTEGER PRIMARY KEY, x)")
        connection.execute("CREATE TABLE b (n INTEGER PRIMARY KEY)")
    writers = [_writer(path, n) for n in range(3)]
    said: list[int] = []
    try:
        for number in range(3, 8):
            victim = writers.pop(0)
            assert victim.stdout is not None
            said.extend(int(victim.stdout.readline()) for _ in range(10))
            os.kill(victim.pid, signal.SIGKILL)
            said.extend(int(line) for line in victim.stdout if line.endswith(b"\n"))
            victim.wait(10)
            victim.stdout.close()
            writers.append(_writer(path, number))
    finally:
        for writer in writers:
            writer.kill()
            writer.communicate()
    with closing(reading(path)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        pairs = [
            [row[0] for row in connection.execute(f"SELECT n FROM {table}")]  # noqa: S608 - the test's own tables
            for table in ("a", "b")
        ]
    assert set(pairs[0]) == set(pairs[1])  # both rows of a commit, or none
    assert set(said) <= set(pairs[0])  # what was said was there


def _writer(path: Path, number: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - the test's own code
        [sys.executable, "-c", _WRITER, str(path), str(number * 1_000_000)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
    )
