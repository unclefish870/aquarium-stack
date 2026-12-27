"""Django's backend and the one queue of all writers (DAT-11)."""

import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.bootstrap import django_core
from app.entrypoints.web.wsgi import SITE
from app.platform import database_engine, django_setup
from app.platform.database import DatabaseBusyError
from app.platform.orm import retrying, translated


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
        app=SimpleNamespace(paths=SimpleNamespace(development=True))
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
