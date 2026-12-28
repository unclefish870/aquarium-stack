"""Django's backend and the one queue of all writers (DAT-11)."""

import errno
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.bootstrap import django_core
from app.entrypoints.web.wsgi import SITE
from app.kernel.events import Event
from app.platform import database_engine, disk_repair, django_setup
from app.platform.database import DatabaseBusyError
from app.platform.orm import retrying, translated
from app.platform.shared_sync import DatabaseDiskError


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "core.sqlite"
    django_setup.setup(django_core(path, tmp_path / "program.sqlite", "en", None))
    _run("CREATE TABLE counter (n INTEGER)")
    _run("INSERT INTO counter VALUES (0)")
    yield path
    django_setup.close_connections()


def _run(statement: str) -> list[tuple[object, ...]]:
    from django.db import connection  # noqa: PLC0415 - after setup

    with connection.cursor() as cursor:
        cursor.execute(statement)
        return list(cursor.fetchall()) if cursor.description else []


def test_a_transaction_has_the_turn_from_its_first_read_on(database: Path) -> None:
    """What it read stays true until it commits, so it never runs its block again."""
    turned: list[bool] = []

    def other() -> None:
        with database_engine.queue(database).turn(0.05):
            turned.append(True)

    tries = 0
    for attempt in retrying():
        with attempt:
            tries += 1
            assert _run("SELECT n FROM counter") == [(0,)]
            thread = threading.Thread(target=lambda: _refused(other, turned))
            thread.start()
            thread.join(10)
            _run("UPDATE counter SET n = n + 1")
    assert turned == [False]
    assert tries == 1
    other()  # the turn is free again
    assert _run("SELECT n FROM counter") == [(1,)]


def _refused(call: object, seen: list[bool]) -> None:
    try:
        call()  # type: ignore[operator]  # a function of this test
    except DatabaseBusyError:
        seen.append(False)


def test_a_read_never_waits_and_a_single_write_does(
    database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.platform.write_queue.PATIENCE_SECONDS", 0.05)
    has, ends = threading.Event(), threading.Event()

    def hold() -> None:
        with database_engine.queue(database).turn():
            has.set()
            ends.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert has.wait(10)
    assert _run("SELECT n FROM counter") == [(0,)]
    with pytest.raises(DatabaseBusyError), translated():
        _run("UPDATE counter SET n = 5")
    ends.set()
    holder.join(10)
    _run("UPDATE counter SET n = 5")
    assert _run("SELECT n FROM counter") == [(5,)]


def test_a_block_that_fails_gives_its_turn_back(database: Path) -> None:
    from django.db import transaction  # noqa: PLC0415 - after setup

    with pytest.raises(ZeroDivisionError), transaction.atomic():
        _run("UPDATE counter SET n = 9")
        raise ZeroDivisionError
    had: list[bool] = []

    def take() -> None:
        with database_engine.queue(database).turn(0):  # an error when somebody still has it
            had.append(True)

    other = threading.Thread(target=take)
    other.start()
    other.join(10)
    assert had == [True]
    assert _run("SELECT n FROM counter") == [(0,)]


def test_a_request_that_waited_too_long_for_its_turn_answers_503_and_is_sent_again(
    database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The steward sends it again with the same ID; before its turn it changed nothing."""
    from django.http import HttpResponse  # noqa: PLC0415 - after setup
    from django.test import RequestFactory  # noqa: PLC0415

    from app.entrypoints.web.once import OnceMiddleware  # noqa: PLC0415

    monkeypatch.setattr("app.platform.write_queue.PATIENCE_SECONDS", 0.05)
    request = RequestFactory().post("/api/v1/thing", b"{}", content_type="application/json")
    request.META[SITE] = SimpleNamespace(
        app=SimpleNamespace(commands=(), paths=SimpleNamespace(development=True))
    )
    ran: list[bool] = []

    def view(_request: object) -> HttpResponse:
        ran.append(True)
        return HttpResponse(b"done")

    has, ends = threading.Event(), threading.Event()

    def hold() -> None:
        with database_engine.queue(database).turn():
            has.set()
            ends.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert has.wait(10)
    lost = OnceMiddleware(view)(request)
    ends.set()
    holder.join(10)
    assert (lost.status_code, lost["Retry-After"], ran) == (503, "0", [])
    assert OnceMiddleware(view)(request).status_code == 200


def _change(answered: list[str]) -> None:
    from django.db import transaction  # noqa: PLC0415 - after setup

    with transaction.atomic():
        _run("UPDATE counter SET n = n + 1")
        transaction.on_commit(lambda: answered.append("hook"))
    answered.append("answer")
    django_setup.close_connections()


def test_no_change_is_answered_before_it_is_on_the_disk_nor_any_after_the_disk_failed(
    database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DAT-14: one thread waits for the disk for all; a failure refuses changes until a repair."""
    from app.platform.sqlite_backend.base import release_everywhere  # noqa: PLC0415 - after setup

    begun, goes_on = threading.Event(), threading.Event()
    answered: list[str] = []
    sync = os.fdatasync

    def slow(file: int) -> None:
        begun.set()
        assert goes_on.wait(10)
        sync(file)

    def fail(_file: int) -> None:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(os, "fdatasync", slow)
    threads = [threading.Thread(target=_change, args=(answered,)) for _ in range(3)]
    for thread in threads:
        thread.start()
    assert begun.wait(10)
    while _run("SELECT n FROM counter") != [(3,)]:  # the others go on writing meanwhile
        time.sleep(0.01)
    assert answered == []
    assert release_everywhere() == 3  # a restore closes none that still has hooks to run
    goes_on.set()
    for thread in threads:
        thread.join(10)
    assert sorted(answered) == ["answer"] * 3 + ["hook"] * 3

    monkeypatch.setattr(os, "fdatasync", fail)
    for _ in range(2):  # the one that met the failure, and one that is refused at once
        with pytest.raises(DatabaseDiskError):
            _change(answered)
        monkeypatch.undo()
    with pytest.raises(DatabaseDiskError):
        _run("UPDATE counter SET n = 0")
    assert len(answered) == 6
    assert _run("SELECT n FROM counter") == [(4,)]  # the refused ones changed nothing
    assert database_engine.repair(database)
    _change(answered)
    assert _run("SELECT n FROM counter") == [(5,)]


@pytest.fixture
def failed(database: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A database whose last change the disk did not keep."""

    def fail(_file: int) -> None:
        raise OSError(errno.EIO, "Input/output error")

    with monkeypatch.context() as patched, pytest.raises(DatabaseDiskError):
        patched.setattr(os, "fdatasync", fail)
        _change([])
    return database


def test_a_repair_waits_for_a_restore_and_tries_again_while_the_disk_fails(
    failed: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    restores = [True]
    step = disk_repair.repairing([failed], lambda: restores[0])
    step()
    assert database_engine.needs_repair(failed)
    restores[0] = False

    def still_fails(_database: Path) -> bool:
        raise sqlite3.OperationalError("disk I/O error")

    with monkeypatch.context() as patched:
        patched.setattr(database_engine, "repair", still_fails)
        step()
        step()
    assert database_engine.needs_repair(failed)
    step()
    assert not database_engine.needs_repair(failed)
    events = [
        record.getMessage() for record in caplog.records if record.name.endswith("disk_repair")
    ]
    assert events == [Event.DATABASE_REPAIR_FAILED, Event.DATABASE_DISK_REPAIRED]


def test_health_shows_a_failed_disk_until_the_repair(failed: Path) -> None:
    probe = disk_repair.DiskProbe("disk", [failed])
    assert not probe.healthy()
    assert database_engine.repair(failed)
    assert probe.healthy()
