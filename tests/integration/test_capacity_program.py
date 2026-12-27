"""The capacity regulator in the real program (CTR-16, UI-02): more web workers under load.

`serve` runs on temporary volumes (tests/support/serving.py) with its real watcher, stewards and
Granians. Many callers at once fill the steward's queue: the watcher's regulator asks for a third
worker, `serve` starts it. Once the load is low for a minute, the regulator drains the oldest
worker: the steward sends it nothing new, `serve` ends it once nothing is open at it. A light load
runs on meanwhile, and every one of its requests gets an answer of the program.

In a variant with exactly one web worker the regulator only ever renews it: the old one ends before
the new one starts, and the steward holds the requests of a load that goes on meanwhile.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.bootstrap import paths_from
from app.entrypoints.web.steward_state import WEB, places_of, read_counts
from app.kernel.paths import PATHS_VARIABLE, AppPaths
from app.platform.serve_state import ServeState, read_state, state_path
from app.platform.variant import MOST_WORKERS
from app.platform.watcher_state import read_watcher_state, state_file
from conftest import ROOT
from load_test import Browser
from ports import free_port

# Callers at once: more than the 64 threads of two workers, so that requests wait in the steward.
CALLERS = 160
# How long the load may take to bring a third worker, and the regulator to take one away after:
# a minute of low load, its drain and the end of the worker.
UP_SECONDS = 90.0
DOWN_SECONDS = 150.0

pytestmark = [
    pytest.mark.serial,  # under load, with times that count
    pytest.mark.deep,  # a stress test of Aquarium Core: only with the package complete (QUA-14)
]
# Read by every Python of `serve` as it starts, before the program's own modules: the only web
# worker is over its limit from the start, and its renewal waits for no quiet moment longer than
# this.
RENEW_SOON = """
from app.platform import variant
variant.RENEW_BYTES = 1
from app.platform import regulator
regulator.QUIET_MOST_SECONDS = 2.0
"""
RENEWAL_SECONDS = 90.0
# The longest a request may wait at the steward for the new web worker.
HELD_SECONDS = 30.0


@dataclass(frozen=True)
class Serving:
    """A running `serve`."""

    base: str
    config: Path
    paths: AppPaths

    def state(self) -> ServeState:
        state = read_state(state_path(self.config))
        assert state is not None, "serve ended"
        return state

    def code(self) -> str:
        return (self.config / "web" / "setup_code").read_text(encoding="ascii").strip()


@contextmanager
def _serve(root: Path, **extra: str) -> Iterator[Serving]:
    """`serve` on volumes below `root`, with more variables in its environment."""
    folders = {name: root / name for name in ("config", "backups", "secrets", "data")}
    for folder in folders.values():
        folder.mkdir()
    port = free_port()
    paths = {"program": str(ROOT), **{name: str(path) for name, path in folders.items()}}
    environ = {**os.environ, PATHS_VARIABLE: json.dumps(paths), **extra}
    command = [sys.executable, str(ROOT / "tests" / "support" / "serving.py"), str(port)]
    command.append(str(free_port()))  # aquarium:block external-access
    process = subprocess.Popen(command, env=environ)  # noqa: S603 - the test's own script
    try:
        serving = Serving(f"http://127.0.0.1:{port}", folders["config"], paths_from(environ))
        deadline = time.monotonic() + 60
        while not _answers(serving):
            assert process.poll() is None, "serve ended"
            assert time.monotonic() < deadline, "serve did not start"
            time.sleep(0.2)
        yield serving
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(60)


def _answers(serving: Serving) -> bool:
    """The steward answers, a web worker behind it, and the setup code is there."""
    if not (serving.config / "web" / "setup_code").exists():
        return False
    try:
        return Browser(serving.base).request("GET", "/setup").status == 200
    except OSError:
        return False


class Load:
    """Callers that ask the program again and again until stopped; every answer is counted."""

    def __init__(self, browser: Browser, callers: int, pause: float = 0.0) -> None:
        self._browser = browser
        self._pause = pause
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.statuses: dict[int, int] = {}
        self.longest = 0.0
        self._pool = ThreadPoolExecutor(callers)
        self._calls = [self._pool.submit(self._call) for _ in range(callers)]

    def _call(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            status = self._browser.request("GET", "/api/v1/status").status
            with self._lock:
                self.longest = max(self.longest, time.monotonic() - started)
                self.statuses[status] = self.statuses.get(status, 0) + 1
            self._stop.wait(self._pause)

    def stop(self) -> dict[int, int]:
        self._stop.set()
        for call in self._calls:
            call.result()
        self._pool.shutdown()
        return self.statuses


def _until(seconds: float, done: object) -> None:
    deadline = time.monotonic() + seconds
    while not done():  # type: ignore[operator]  # the caller passes a function
        assert time.monotonic() < deadline
        time.sleep(0.5)


@pytest.fixture
def serving(tmp_path: Path) -> Iterator[Serving]:
    with _serve(tmp_path) as running:
        yield running


@pytest.mark.skipif(MOST_WORKERS == 1, reason="this variant has exactly one web worker")
@pytest.mark.skipif(
    (os.process_cpu_count() or 1) < 4, reason="a third worker needs a third core, and load"
)
def test_load_adds_a_web_worker_and_a_low_load_drains_one_without_losing_a_request(
    serving: Serving,
) -> None:
    admin = Browser(serving.base)
    admin.set_up(serving.code())
    assert serving.state().workers == 2  # the start: two
    heavy = Load(admin, CALLERS)
    try:
        _until(UP_SECONDS, lambda: serving.state().workers >= 3)  # a third
    finally:
        statuses = heavy.stop()
    assert set(statuses) == {200}, statuses
    grown = serving.state()
    watcher = read_watcher_state(state_file(serving.paths.watcher))
    assert watcher is not None
    assert watcher.capacity.steps.get("up", 0) >= 1
    assert watcher.capacity.last["reason"] in {"queue", "threads", "cpu"}
    names = {name for name in grown.pids if name.startswith("web-")}
    # A light load goes on while the regulator takes a worker away again: light for the places and
    # for the CPU alike, a caller that pauses (two without a pause keep two cores busy).
    light = Load(admin, 2, pause=0.2)
    try:
        _until(DOWN_SECONDS, lambda: serving.state().workers < grown.workers)
        _until(30.0, lambda: not serving.state().draining)
    finally:
        statuses = light.stop()
    assert set(statuses) == {200}, statuses  # none lost while one was drained
    after = serving.state()
    ended = names - set(after.pids)
    assert len(ended) == 1  # the drained one ended, and none was started in its place
    watcher = read_watcher_state(state_file(serving.paths.watcher))
    assert watcher is not None
    assert watcher.capacity.steps.get("down", 0) >= 1
    assert after.workers >= 2  # never below two


@pytest.mark.skipif(MOST_WORKERS != 1, reason="this variant has several web workers")
def test_the_only_web_worker_is_renewed_under_load_without_losing_a_request(tmp_path: Path) -> None:
    patches = tmp_path / "patches"
    patches.mkdir()
    (patches / "sitecustomize.py").write_text(RENEW_SOON, encoding="utf-8")
    root = tmp_path / "volumes"
    root.mkdir()
    path = f"{patches}:{ROOT / 'src'}:{os.environ.get('PYTHONPATH', '')}"
    with _serve(root, PYTHONPATH=path) as serving:
        admin = Browser(serving.base)
        admin.set_up(serving.code())
        first = {name: pid for name, pid in serving.state().pids.items() if name.startswith("web-")}
        assert len(first) == 1
        load = Load(admin, 8)
        most = 0

        def renewed() -> bool:
            nonlocal most
            web = {name for name in serving.state().pids if name.startswith("web-")}
            most = max(most, len(web))
            return bool(web) and not web & set(first)  # one that crashed keeps its name

        try:
            deadline = time.monotonic() + RENEWAL_SECONDS
            while not renewed():
                assert time.monotonic() < deadline, "the web worker was not renewed"
                time.sleep(0.02)
            time.sleep(3)  # the load goes on with the new one
        finally:
            statuses = load.stop()
        assert set(statuses) == {200}, statuses
        assert most == 1  # never two, not even for a moment
        watcher = read_watcher_state(state_file(serving.paths.watcher))
        assert watcher is not None
        assert watcher.capacity.steps == {"renew": 1}
        counts = read_counts(places_of(serving.paths, WEB).counts)
        assert counts is not None
        # Tries while no worker listened, held at the steward: none that a worker had begun.
        assert set(counts.lost) <= {"refused"}
        assert load.longest < HELD_SECONDS
        assert admin.request("GET", "/api/v1/session").status == 200  # the sessions stay
