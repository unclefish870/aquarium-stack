"""The fixed technical values of Aquarium Reef: its processes, their threads and sizes (UI-02).

Every variant has this file with the same names, and only these values tell its processes from those
of another one; the code that uses them is the same. They are constants, never settings (CTR-16).
"""

# The web workers: at least two, so that one answers while the other is renewed or starts anew, and
# at most one per usable core (`None`: no number of its own beyond the cores).
MIN_WORKERS = 2
MOST_WORKERS: int | None = None
# The threads of a web worker: the most requests it holds, long downloads and streams of events
# among them; the steward sends it one fewer, so that the watcher's `/health` always gets through.
THREADS = 32
# The most short requests, whose answers do not flow yet, the steward sends one web worker at once:
# a worker runs Python one thread at a time, and more such requests only fight for it; the
# regulator adds a worker instead (platform/regulator.py).
SHORT_REQUESTS = 4
# A web worker is renewed when its memory grew beyond this; far below the limit at which Granian
# replaces it without draining it.
RENEW_BYTES = 768 * 1024 * 1024
WORKER_MAX_RSS_MB = 1024
# The pause before a child that crashed for the first time starts again; the next ones grow.
FIRST_PAUSE_SECONDS = 1.0
# multiwriter 0.7.0 makes one index per database (`-mwidx`) of this size in /dev/shm, for databases
# up to 32 GiB (2^24 pages and 4 Mi versions), and a header with its locks (`-mwlock`): /dev/shm
# holds them for three databases, the core's, the program's and one a restore checks.
INDEX_BYTES = 218_656_768
LOCK_BYTES = 303_104
SHM_NEEDED = 3 * (INDEX_BYTES + LOCK_BYTES)
