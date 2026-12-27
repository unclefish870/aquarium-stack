"""The capacity regulator with one web worker (CTR-16, UI-02): its renewal, and no second one.

`serve` is a small model that starts the new worker once the old one is gone, as the supervisor
does (tests/unit/entrypoints/web/test_one_web_worker.py).
"""

from dataclasses import dataclass, field

from hypothesis import given, settings
from hypothesis import strategies as st

from app.platform.capacity import CHANGE_SECONDS, HOLD_SECONDS, RELIEF_SECONDS, Memory
from app.platform.regulator import (
    DRAINING,
    LIFETIME_SECONDS,
    MOST,
    QUIET_MOST_SECONDS,
    QUIET_SECONDS,
    RENEW_GAP_SECONDS,
    STARTING,
    STEADY,
    Reading,
    Regulator,
    Step,
    WebWorker,
)
from app.platform.variant import RENEW_BYTES, WORKER_MAX_RSS_MB

ROOM = Memory(1 << 30, 8 << 30)  # 1 GiB of 8 in use
SHORT = Memory(7 << 30, 8 << 30)


@dataclass
class Serve:
    """`serve` as the regulator sees it, with one web worker at most at any time."""

    now: float = 0.0
    name: str = "web-1"
    born: float = 0.0
    rss: int = 0
    draining: float | None = None
    ready_after: float = 2.0
    drain_after: float = 1.0
    names: list[str] = field(default_factory=lambda: ["web-1"])

    def follow(self, step: Step) -> None:
        if self.name in step.drain and self.draining is None:
            self.draining = self.now
        if self.draining is not None and self.now - self.draining >= self.drain_after:
            self.name = "web-2" if self.name == "web-1" else "web-1"
            self.names.append(self.name)
            self.draining, self.born, self.rss = None, self.now, 0

    def reading(self, **load: object) -> Reading:
        age = self.now - self.born
        worker = WebWorker(self.name, age >= self.ready_after, age, self.rss)
        taking = () if self.draining is not None else (worker,)
        gone = () if self.draining is None else (self.name,)
        fields: dict[str, object] = {"memory": ROOM, **load}
        return Reading(self.now, taking, gone, **fields)  # type: ignore[arg-type]  # keyword arguments from a dict


def _run(
    regulator: Regulator, serve: Serve, seconds: int, **load: object
) -> tuple[Regulator, list[Step]]:
    """One reading a second, `serve` following each step."""
    steps = []
    for _ in range(seconds):
        regulator, step = regulator.observe(serve.reading(**load))
        serve.follow(step)
        steps.append(step)
        serve.now += 1.0
    return regulator, steps


def _alone() -> Regulator:
    return Regulator(most=1, cores=4, target=1)


def test_a_worker_that_ran_its_lifetime_is_drained_first_and_then_started_anew() -> None:
    serve = Serve(born=-LIFETIME_SECONDS)
    _, steps = _run(_alone(), serve, 60)
    renew = [s for s in steps if s.change]
    assert [(s.change, s.reason, s.worker, s.status, s.target) for s in renew] == [
        ("renew", "lifetime", "web-1", DRAINING, 1)
    ]
    assert serve.names == ["web-1", "web-2"]
    after = [s.status for s in steps[steps.index(renew[0]) + 1 :]]
    assert STARTING in after
    assert after[-1] == STEADY


def test_the_renewal_waits_for_a_quiet_moment() -> None:
    serve = Serve(rss=RENEW_BYTES)
    regulator, busy = _run(_alone(), serve, 100, short=1, busy=3)
    assert not [s for s in busy if s.change]
    # Only answers that flow are open now: they continue on the new worker.
    _, quiet = _run(regulator, serve, int(QUIET_SECONDS) + 2, busy=2)
    assert [(s.change, s.reason) for s in quiet if s.change] == [("renew", "memory")]
    assert quiet[int(QUIET_SECONDS) - 1].change == ""


def test_the_renewal_never_waits_longer_than_its_limit_even_under_full_load() -> None:
    serve = Serve(rss=RENEW_BYTES)
    _, steps = _run(_alone(), serve, int(QUIET_MOST_SECONDS) + 5, short=4, busy=15, queue_seconds=9)
    found = [index for index, s in enumerate(steps) if s.change]
    assert len(found) == 1
    assert 0 <= found[0] - QUIET_MOST_SECONDS <= 3  # it became due once the worker answered
    assert steps[30].status == MOST  # the load wants more than the one that may run


def test_a_worker_that_grew_far_too_large_is_renewed_at_once_under_full_load() -> None:
    """Granian, which starts the new one beside the old one, has no limit of its own here."""
    serve = Serve(rss=WORKER_MAX_RSS_MB * 1024 * 1024)
    _, steps = _run(_alone(), serve, 30, short=4, busy=15, queue_seconds=9)
    assert [(s.change, s.reason) for s in steps if s.change] == [("renew", "memory")]


def test_two_renewals_keep_their_gap() -> None:
    serve = Serve(born=-LIFETIME_SECONDS)
    regulator, _ = _run(_alone(), serve, 30)
    serve.rss = RENEW_BYTES
    _, steps = _run(regulator, serve, int(RENEW_GAP_SECONDS) + 30)
    second = next(index for index, s in enumerate(steps) if s.change)
    assert second >= RENEW_GAP_SECONDS - 30


def test_the_emergency_mode_knows_no_stage_of_fewer_web_workers() -> None:
    serve = Serve()
    regulator, down = _run(
        _alone(), serve, int(HOLD_SECONDS + 2 * CHANGE_SECONDS) + 5, memory=SHORT
    )
    assert _stages(down) == [0, 1, 3]
    _, up = _run(regulator, serve, int(RELIEF_SECONDS + 2 * CHANGE_SECONDS) + 5)
    assert _stages(up) == [3, 1, 0]
    assert serve.names == ["web-1"]


def _stages(steps: list[Step]) -> list[int]:
    found: list[int] = []
    for step in steps:
        if not found or found[-1] != step.stage:
            found.append(step.stage)
    return found


@settings(max_examples=40, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(0, 15), st.integers(0, 4), st.floats(0, 9), st.floats(0, 4),
            st.integers(0, 100), st.integers(0, 2 * RENEW_BYTES),
        ),
        max_size=20,
    )
)  # fmt: skip
def test_whatever_the_load_one_worker_is_all_it_ever_wants(
    loads: list[tuple[int, int, float, float, int, int]],
) -> None:
    serve = Serve()
    regulator = _alone()
    for busy, short, queue, cores, used, rss in loads:
        serve.rss = rss
        regulator, steps = _run(
            regulator, serve, 40,
            busy=busy, short=short, queue_seconds=queue, web_cores=cores, memory=Memory(used, 100),
        )  # fmt: skip
        assert {s.target for s in steps} == {1}
        assert not any(s.web_first for s in steps)
        assert {s.change for s in steps} <= {"", "renew"}
