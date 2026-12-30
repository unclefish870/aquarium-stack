"""The calls that may change data (DAT-11): who waits for whom, and that each counts once."""

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.platform import database_engine, django_setup, request_ids, write_queue
from app.platform.config_files import ConfigFiles
from app.platform.document_record import Changeset, Put
from app.platform.document_writer import DocumentFiles
from app.platform.documents import group_file
from app.platform.once_run import LostCommit, Shape, run_once
from app.platform.request_ids import Answer
from app.platform.routers import CORE, PROGRAM
from databases import core_database

SHAPE = Shape[str](
    answer_of=lambda done: Answer(0, (), done.encode()),
    replayed=lambda answer: answer.body.decode(),
    failed=lambda done: done == "failed",
    goes_out=lambda done: done != "failed",
    what="test",
)


@pytest.fixture(autouse=True)
def _database(tmp_path: Path) -> None:
    core_database(tmp_path / "core.sqlite")


def _count(name: str) -> int:
    from app.platform.models import RequestAnswer  # noqa: PLC0415 - Django is set up

    return RequestAnswer.objects.filter(headers=name).count()


def _save(name: str) -> None:
    from app.platform.models import RequestAnswer  # noqa: PLC0415 - Django is set up

    now = datetime.now(UTC)
    key = request_ids.new_key()
    RequestAnswer.objects.create(key=key, at=now, status=200, headers=name, body=b"")


def _other() -> str:
    _save("other")
    return ""


def _in_thread(call: Callable[[], object]) -> threading.Thread:
    def run() -> None:
        try:
            call()
        finally:
            django_setup.close_connections()

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def test_others_save_while_a_call_waits_for_someone_outside_which_happens_once() -> None:
    """The same call sent twice waits for the first one and gets its answer."""
    waits, answers = threading.Event(), threading.Event()
    sent: list[int] = []
    results: list[str] = []
    key = request_ids.new_key()

    def send() -> str:
        sent.append(1)
        waits.set()
        assert answers.wait(10)
        _save("sent")
        return "done"

    def call() -> None:
        results.append(run_once(key, send, SHAPE, development=True, apart=True))

    threads = [_in_thread(call)]
    assert waits.wait(10)
    threads.append(_in_thread(call))
    run_once(request_ids.new_key(), _other, SHAPE, development=True)
    assert _count("other") == 1
    answers.set()
    for thread in threads:
        thread.join(10)
    assert (sent, results, _count("sent")) == ([1], ["done", "done"], 1)


@pytest.mark.parametrize("document_first", [False, True])
def test_a_call_that_lost_changes_once_when_it_comes_again(
    tmp_path: Path, *, document_first: bool
) -> None:
    """Somebody saved between its first read and its first write: the next try is first.

    What it changed besides the databases counts once too (platform/lost_tries.py).
    """
    key = request_ids.new_key()
    tries: list[int] = []
    config = ConfigFiles(tmp_path)
    config.write("part", b"")
    documents = DocumentFiles(tmp_path / "documents", config, tmp_path / "locks")

    def call() -> str:
        tries.append(_count("mine"))
        with config.appending("part") as part:
            part.write(b"piece")
        if len(tries) == 1:
            _in_thread(_other).join(10)
        if document_first:
            documents.write_one("system", Changeset([Put("t", 1, {"tries": len(tries)})]))
        try:
            _save("mine")
        except Exception:  # as the web, which answers any error itself
            return "failed"
        return "done"

    with pytest.raises(LostCommit):
        run_once(key, call, SHAPE, development=True)
    assert _count("mine") == 0
    assert (tmp_path / "part").read_bytes() == b""
    assert not group_file(tmp_path / "documents", "system").exists()
    assert run_once(key, call, SHAPE, development=True) == "done"
    assert run_once(key, call, SHAPE, development=True) == "done"  # the stored answer
    assert (tries, _count("mine"), _count("other")) == ([0, 0], 1, 1)
    assert (tmp_path / "part").read_bytes() == b"piece"
    assert request_ids.answered(key, CORE) is not None
    assert request_ids.answered(key, PROGRAM) is None


def test_a_call_whose_turn_does_not_come_in_time_changes_once_when_it_comes_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it changed besides the databases goes, also when it answers any error itself."""
    monkeypatch.setattr(write_queue, "patience", lambda: 0.05)
    key = request_ids.new_key()
    config = ConfigFiles(tmp_path)
    config.write("part", b"")
    begun, over = threading.Event(), threading.Event()

    def busy() -> None:
        with database_engine.turn(tmp_path / "core.sqlite"):
            begun.set()
            assert over.wait(10)

    def call() -> str:
        with config.appending("part") as part:
            part.write(b"piece")
        try:
            _save("mine")
        except Exception:  # as the web, which answers any error itself
            return "failed"
        return "done"

    other = _in_thread(busy)
    assert begun.wait(10)
    with pytest.raises(LostCommit):
        run_once(key, call, SHAPE, development=True)
    over.set()
    other.join(10)
    assert (tmp_path / "part").read_bytes() == b""
    assert run_once(key, call, SHAPE, development=True) == "done"
    assert (_count("mine"), (tmp_path / "part").read_bytes()) == (1, b"piece")


def test_a_finished_upload_is_taken_whole_or_not_at_all(tmp_path: Path) -> None:
    """Its new name is the same file: a lost try that cut the part would cut what was taken."""
    config = ConfigFiles(tmp_path)
    config.write("part", b"")
    lost: list[bool] = []

    def call() -> str:
        with config.appending("part") as part:
            part.write(b"piece")
        if not lost:
            _in_thread(_other).join(10)
        lost.append(True)
        config.link("part", "taken")
        config.move("taken", "archive")
        _save("mine")
        return "done"

    key = request_ids.new_key()
    with pytest.raises(LostCommit):
        run_once(key, call, SHAPE, development=True)
    assert not (tmp_path / "archive").exists()
    assert run_once(key, call, SHAPE, development=True) == "done"
    assert (tmp_path / "archive").read_bytes() == b"piece"
