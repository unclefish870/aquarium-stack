"""The fixed technical values of Aquarium Cove: its processes, their threads and sizes (UI-02).

Every variant has this file with the same names, and only these values tell its processes from those
of another one; the code that uses them is the same. They are constants, never settings (CTR-16).
"""

# The web workers: exactly one. It counts and caches for the whole program, so two never run at the
# same time, not even while one is renewed: the old one ends first, and the steward holds the
# requests until the new one answers (platform/regulator.py).
MIN_WORKERS = 1
MOST_WORKERS: int | None = 1
# The threads of the web worker: the most requests it holds, long downloads and streams of events
# among them; the steward sends it one fewer, so that the watcher's `/health` always gets through.
THREADS = 16
# The most short requests, whose answers do not flow yet, the steward sends the web worker at once:
# it runs Python one thread at a time, and more such requests only fight for it; they wait at the
# steward instead.
SHORT_REQUESTS = 4
# The web worker is renewed in a quiet moment when its memory grew beyond the first, and at once,
# however busy it is, beyond the second. Granian has no limit of its own here, since it would start
# the new worker beside the old one.
RENEW_BYTES = 512 * 1024 * 1024
WORKER_MAX_RSS_MB = 768
# The pause before a child that crashed for the first time starts again: none, since no second web
# worker answers meanwhile; the next ones grow.
FIRST_PAUSE_SECONDS = 0.0
# What /dev/shm must hold: only the empty lock files of the databases and the documents
# (platform/write_queue.py), since SQLite keeps the index of its log beside the database.
SHM_NEEDED = 1024 * 1024
