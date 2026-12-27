"""The one queue of everyone who writes (DAT-11): in turn, with a limit, and never a dead holder."""

import multiprocessing
import os
import signal
import threading
import time
from multiprocessing.synchronize import Event
from pathlib import Path

import pytest

from app.platform.database_transactions import DatabaseBusyError
from app.platform.write_queue import PATIENCE_SECONDS, WriteQueue, patience, queue_at

_CONTEXT = multiprocessing.get_context("fork")


def _holds(path: Path, has: Event, ends: Event) -> None:
    """Another process that has the turn until it is told, or killed."""
    with WriteQueue(path, "core.sqlite").turn():
        has.set()
        ends.wait(30)


def _elsewhere(path: Path) -> tuple[multiprocessing.process.BaseProcess, Event]:
    has, ends = _CONTEXT.Event(), _CONTEXT.Event()
    process = _CONTEXT.Process(target=_holds, args=(path, has, ends))
    process.start()
    assert has.wait(10)
    return process, ends


def test_a_free_turn_is_taken_at_once_and_again_inside_itself(tmp_path: Path) -> None:
    queue = WriteQueue(tmp_path / "queue", "core.sqlite")
    with queue.turn(0), queue.turn(0):
        pass
    with pytest.raises(RuntimeError, match="does not have the turn"):
        queue.leave()
    with queue.turn(0):
        pass


def test_the_threads_of_a_process_have_their_turns_in_the_order_they_came(tmp_path: Path) -> None:
    queue = WriteQueue(tmp_path / "queue", "core.sqlite")
    order: list[int] = []

    def wait(number: int) -> None:
        with queue.turn(10):
            order.append(number)

    threads = []
    with queue.turn():
        for number in range(8):
            thread = threading.Thread(target=wait, args=(number,))
            thread.start()
            threads.append(thread)
            while len(queue._waiting) <= number:
                time.sleep(0.001)
    for thread in threads:
        thread.join(10)
    assert order == list(range(8))


def test_whoever_waits_too_long_gives_up_and_the_others_go_on(tmp_path: Path) -> None:
    queue = WriteQueue(tmp_path / "queue", "core.sqlite")
    process, ends = _elsewhere(tmp_path / "queue")
    with pytest.raises(DatabaseBusyError) as refused:
        queue.enter(0.05)
    assert refused.value.params["file"] == "core.sqlite"
    ends.set()
    with queue.turn(10):  # the fetcher still waited for the one that gave up
        pass
    process.join(10)
    with queue.turn(10):
        pass


def test_a_killed_process_gives_its_turn_back(tmp_path: Path) -> None:
    queue = WriteQueue(tmp_path / "queue", "core.sqlite")
    process, _ = _elsewhere(tmp_path / "queue")
    assert process.pid is not None
    os.kill(process.pid, signal.SIGKILL)
    with queue.turn(5):
        pass
    process.join(10)


def _writes(path: Path, counts: Path, name: str, until: float) -> None:
    queue, done = WriteQueue(path, "core.sqlite"), 0
    while time.monotonic() < until:
        with queue.turn(10):
            time.sleep(0.001)
        done += 1
    (counts / name).write_text(str(done))


def test_no_process_has_its_turn_twice_while_another_waits(tmp_path: Path) -> None:
    """Without the gate, the one that just wrote takes the turn again before the others wake."""
    until = time.monotonic() + 1.0
    processes = [
        _CONTEXT.Process(target=_writes, args=(tmp_path / "queue", tmp_path, f"n{n}", until))
        for n in range(3)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
    counts = sorted(int((tmp_path / f"n{n}").read_text()) for n in range(3))
    assert counts[0] > 20
    assert counts[2] <= 2 * counts[0]


def test_a_request_waits_less_long_than_a_job(monkeypatch: pytest.MonkeyPatch) -> None:
    assert patience() == PATIENCE_SECONDS
    monkeypatch.setattr("app.platform.write_queue.is_request_worker", lambda: True)
    assert patience() < 10


def test_a_process_has_one_queue_per_lock_file(tmp_path: Path) -> None:
    assert queue_at(tmp_path / "a", "x") is queue_at(tmp_path / "a", "y")
    assert queue_at(tmp_path / "a", "x") is not queue_at(tmp_path / "b", "x")
