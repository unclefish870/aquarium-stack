"""The capacity regulator of the one web worker: when it is renewed, and what the jobs may use.

The watcher (entrypoints/watcher.py) feeds it one reading a second and writes what it decided to
its state file; `serve` drains and starts the web worker by it (entrypoints/web/supervisor.py), and
the job slots read the cores it leaves them (CTR-16, UI-02). It is pure: no clock, no files, no
processes, so that its rules are tested with readings alone.

- **One web worker**, always: it counts and caches for the whole program, so two never run at the
  same time. When the load wants more than it has places for, the status says so (`MOST`).
- **Renewal:** a worker that ran `LIFETIME_SECONDS`, or whose memory grew beyond `RENEW_BYTES`, is
  drained, and `serve` starts the new one once it is gone. The steward holds the requests
  meanwhile, so the renewal waits for a quiet moment: until no short request has been open for
  `QUIET_SECONDS`, at most `QUIET_MOST_SECONDS` long, and not at all once the memory reached
  `WORKER_MAX_RSS_MB`. Two renewals are at least `RENEW_GAP_SECONDS` apart.
- **The memory emergency mode** (`capacity.EmergencyMode`) runs inside: jobs one at a time, then no
  new jobs.
"""

import math
from dataclasses import dataclass, field, replace

from app.platform.capacity import SHORT_REQUESTS, THREADS, Decision, EmergencyMode, Memory

# The load wants more than one worker takes once requests waited this long without a pause, or
# above this share of its places.
QUEUE_SECONDS = 2.0
BUSY_HIGH = 0.80
# When the worker is renewed, and how far apart.
LIFETIME_SECONDS = 24 * 3600.0
RENEW_BYTES = 512 * 1024 * 1024
RENEW_GAP_SECONDS = 300.0
# Granian gets no limit of its own: it would start the new worker beside the old one.
WORKER_MAX_RSS_MB = 768
QUIET_SECONDS = 5.0
QUIET_MOST_SECONDS = 1800.0
# A drain `serve` did not finish within this long is forgotten, so that the regulator goes on.
DRAIN_FORGET_SECONDS = 120.0

# What the regulator does now, for `status`, the log and `/metrics`.
STEADY = "steady"  # nothing to do
STARTING = "starting"  # waits until the worker answers
DRAINING = "draining"  # waits until the drained worker ended
MOST = "most"  # the load wants more than one worker takes
# The one step it takes, and why.
RENEW = "renew"
LIFETIME = "lifetime"
MEMORY = "memory"


@dataclass(frozen=True, slots=True)
class WebWorker:
    """The web worker while it takes requests (not while it is drained).

    Attributes:
        name: `web-<n>`.
        ready: It answered since it started.
        age: Seconds since it started.
        rss: Its memory in bytes (its Granian with the worker), 0 when unknown.
    """

    name: str
    ready: bool
    age: float
    rss: int = 0


@dataclass(frozen=True, slots=True)
class Reading:
    """What the watcher measured in one second.

    Attributes:
        now: Monotonic seconds.
        workers: The web worker, none while it is drained or gone.
        draining: The web worker `serve` drains now.
        busy: The most requests open at the steward at once in the last second.
        short: Of those, the most short requests, whose answers did not flow yet.
        steward_requests: The most requests the steward holds at once; 0 when unknown.
        queue_seconds: How long requests have waited for the worker without a pause; 0 now while
            none waits.
        cpu_pressure: PSI "some" of the CPU, percent over 10 seconds.
        throttled: The share of the quota's periods the container was held back in.
        cpu_cores: The cores the whole container used in the last second; `None` when unknown.
        memory: The memory, `None` when it cannot be read.
        web_cores: The cores the web worker used in the last second.
        caches_reclaimable: What the caches hold above their least: room they give back.
        caches_exhausted: Every cache holds its least and memory stays short.
    """

    now: float
    workers: tuple[WebWorker, ...]
    draining: tuple[str, ...] = ()
    busy: int = 0
    short: int = 0
    steward_requests: int = 0
    queue_seconds: float = 0.0
    cpu_pressure: float = 0.0
    throttled: float = 0.0
    cpu_cores: float | None = None
    memory: Memory | None = None
    web_cores: float = 0.0
    caches_reclaimable: int = 0
    caches_exhausted: bool = True


@dataclass(frozen=True, slots=True)
class Step:
    """What the regulator decided in one reading.

    Attributes:
        target: The web workers `serve` keeps running: one.
        drain: The web worker `serve` drains and ends.
        status: What it does now: `steady`, `starting`, `draining` or `most`.
        change: `renew`, or empty without a step.
        reason: Why: `lifetime` or `memory`.
        worker: The worker a step renews.
        emergency: The emergency mode's decision when its stage changed, else `None`.
        stage: The emergency mode's stage.
        job_cores: The cores the jobs may use now.
    """

    target: int
    drain: tuple[str, ...]
    status: str
    change: str = ""
    reason: str = ""
    worker: str = ""
    emergency: Decision | None = None
    stage: int = 0
    job_cores: int = 1


@dataclass(frozen=True, slots=True)
class Regulator:
    """The state of the regulator between two readings, immutable.

    Attributes:
        most: The most web workers: one.
        cores: The usable cores, for the jobs.
        target: The web workers it wants: one.
        drain: The worker it asked `serve` to drain, and when; `None` while none is.
        renewed_at: When it last renewed the worker.
        quiet_since: Since when no short request has been open and none waited; `None` while one is.
        due_since: Since when a renewal waits for a quiet moment.
        emergency: The memory emergency mode.
    """

    most: int
    cores: int
    target: int = 1
    drain: tuple[str, float] | None = None
    renewed_at: float = -math.inf
    quiet_since: float | None = None
    due_since: float | None = None
    emergency: EmergencyMode = field(default_factory=EmergencyMode)

    def observe(self, reading: Reading) -> tuple[Regulator, Step]:
        """Takes one reading and returns the new state and what to do."""
        state, decision = self._emergency(reading)
        state, step = state._forget_drain(reading)._track(reading)._step(reading)
        return state, replace(
            step,
            emergency=decision if decision is not None and decision.reason else None,
            stage=state.emergency.stage,
            job_cores=max(1, state.cores - math.ceil(reading.web_cores)),
        )

    def _emergency(self, reading: Reading) -> tuple[Regulator, Decision | None]:
        if reading.memory is None:
            return self, None
        mode, decision = self.emergency.observe(
            reading.memory, reading.now, self.target, caches_exhausted=reading.caches_exhausted
        )
        return replace(self, emergency=mode), decision

    def _forget_drain(self, reading: Reading) -> Regulator:
        """Forgets the drain once the worker ended, or when `serve` did not finish it in time."""
        if self.drain is None:
            return self
        name, begun = self.drain
        running = name in reading.draining or any(w.name == name for w in reading.workers)
        kept = running and reading.now - begun < DRAIN_FORGET_SECONDS
        return self if kept else replace(self, drain=None)

    def _track(self, reading: Reading) -> Regulator:
        """Since when it has been quiet: answers that flow go on at the new worker."""
        quiet = reading.short == 0 and reading.queue_seconds == 0
        since = self.quiet_since if self.quiet_since is not None else reading.now
        return replace(self, quiet_since=since if quiet else None)

    def _step(self, reading: Reading) -> tuple[Regulator, Step]:
        if self.drain is not None:
            return self, self._plain(DRAINING)
        worker = reading.workers[0] if reading.workers else None
        if worker is None or not worker.ready:
            return self, self._plain(STARTING)
        status = MOST if _wants_more(reading) else STEADY
        now, why = reading.now, _renew_reason(worker)
        if not why or now - self.renewed_at < RENEW_GAP_SECONDS:
            return self, self._plain(status)
        since = self.due_since if self.due_since is not None else now
        if not self._may_renew(worker, now, since):
            return replace(self, due_since=since), self._plain(status)
        state = replace(self, drain=(worker.name, now), renewed_at=now, due_since=None)
        return state, replace(state._plain(DRAINING), change=RENEW, reason=why, worker=worker.name)

    def _may_renew(self, worker: WebWorker, now: float, since: float) -> bool:
        """Whether it is quiet, the renewal waited long enough or the worker is far too large."""
        quiet = self.quiet_since is not None and now - self.quiet_since >= QUIET_SECONDS
        too_large = worker.rss >= WORKER_MAX_RSS_MB * 1024 * 1024
        return quiet or too_large or now - since >= QUIET_MOST_SECONDS

    def _plain(self, status: str) -> Step:
        return Step(self.target, () if self.drain is None else (self.drain[0],), status)


def _wants_more(reading: Reading) -> bool:
    """Requests wait for the worker, or most of its short places or of all its places are busy."""
    held = reading.steward_requests or THREADS  # at most what the steward holds
    return (
        reading.queue_seconds > QUEUE_SECONDS
        or reading.short > BUSY_HIGH * min(SHORT_REQUESTS, held)
        or reading.busy > BUSY_HIGH * min(THREADS - 1, held)  # one is left for `/health`
    )


def _renew_reason(worker: WebWorker) -> str:
    """Why the worker is due for renewal: `memory`, `lifetime`, or empty while it is not."""
    if worker.rss >= RENEW_BYTES:
        return MEMORY
    return LIFETIME if worker.age >= LIFETIME_SECONDS else ""
