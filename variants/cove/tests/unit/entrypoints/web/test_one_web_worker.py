"""The supervisor of `serve` with one web worker (CTR-15): never two at the same time."""

import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest

from app.entrypoints.web.steward_state import Counts
from app.entrypoints.web.supervisor import Child, Supervisor
from app.platform.serve_state import ServeState
from app.platform.watcher_state import CapacityState, WatcherState

# starts a program that may read the texts of the repository (QUA-14)
pytestmark = pytest.mark.texts

# Writes when it starts and when it ends, and takes a moment to end, as a web worker does.
WORKER = """
import signal, sys, time
from pathlib import Path
log = Path(sys.argv[1])
def note(what):
    with log.open("a") as file:
        file.write(f"{what} {sys.argv[2]}\\n")
def end(*_):
    time.sleep(0.3)
    note("ended")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, end)
note("started")
time.sleep(60)
"""


def _web(log: Path) -> Callable[[int], Child]:
    def make(number: int) -> Child:
        name = f"web-{number}"
        return Child(name, lambda: [sys.executable, "-c", WORKER, str(log), name], web=number)

    return make


def _decided(path: Path, drain: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    capacity = CapacityState(decided=True, target=1, drain=drain, status="draining")
    WatcherState(capacity=capacity).write(path)


def test_the_new_web_worker_starts_only_once_the_old_one_is_gone(tmp_path: Path) -> None:
    log, watching, counts = tmp_path / "log", tmp_path / "state.json", tmp_path / "counts.json"
    counts.write_text(json.dumps(asdict(Counts(open={}, draining=["web-1"]))))
    _decided(watching, [])
    states: list[dict[str, object]] = []
    make = _web(log)
    deadline = time.monotonic() + 20

    def lines() -> list[str]:
        return log.read_text().splitlines() if log.exists() else []

    def sleep(_seconds: float) -> None:
        time.sleep(0.02)
        states.append(json.loads((tmp_path / "serve.json").read_text()))
        if lines() == ["started web-1"]:  # the regulator renews it, and goes on naming it
            _decided(watching, ["web-1"])
        if "started web-2" in lines() or time.monotonic() > deadline:
            supervisor.stop()

    supervisor = Supervisor(
        [make(1)],
        environ={},
        state_file=tmp_path / "serve.json",
        facts=ServeState(port=8080, cores=4, workers_by_cores=1, threads_limit=16),
        web=make,
        steward_counts=counts,
        threads=lambda _pid: 7,
        watcher_state=watching,
        sleep=sleep,
        stop_seconds=5.0,
    )
    assert supervisor.run()
    # The new one has another name: the regulator still drains the old one's for a moment.
    assert lines() == ["started web-1", "ended web-1", "started web-2", "ended web-2"]
    assert all(len(state["pids"]) <= 1 for state in states)  # type: ignore[arg-type]  # a dict of the state file


def test_a_crashed_web_worker_starts_again_at_once(tmp_path: Path) -> None:
    """No other one answers meanwhile; from the second crash on the pauses grow."""
    starts: list[float] = []

    def crash() -> list[str]:
        starts.append(time.monotonic())
        return [sys.executable, "-c", "raise SystemExit(3)"]

    def sleep(_seconds: float) -> None:
        time.sleep(0.02)
        if len(starts) == 3:
            supervisor.stop()

    supervisor = Supervisor(
        [Child("web-1", crash, web=1)],
        environ={},
        state_file=tmp_path / "serve.json",
        facts=ServeState(port=8080, cores=4, workers_by_cores=1, threads_limit=16),
        threads=lambda _pid: None,
        sleep=sleep,
        stop_seconds=5.0,
    )
    supervisor.run()
    assert starts[1] - starts[0] < 1.0
    assert starts[2] - starts[1] >= 2.0
