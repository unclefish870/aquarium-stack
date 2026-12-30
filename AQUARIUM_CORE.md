# What is Aquarium Core?

Aquarium Core is the base every Aquarium program runs on. In the [README](README.md#aquarium-core), it appears as one
package under one name, the way a job queue or a cache server appears in another stack. This page opens it up. Every
variant of [the family](README.md#which-one-suits-you) has this core, and most of it is the same code in each. Where
they differ, the name follows in brackets: (Cove), (Reef) or (Cove, Reef). Anything without a mark applies to every
variant.

It goes into detail on purpose. Do not let that put you off: a finished package is no less complex inside; you just
rarely open it. And you do not have to run, configure or tune any of this. It works underneath, and your agent builds
on it through fixed interfaces.

## The tank and its parts

A tank has to be watertight, the pump has to keep running, someone has to watch the temperature, and the filter has
to take out what builds up. In a container, the same jobs exist, and in Aquarium each of them has a name, a place in
the code and tests of its own. Together these parts are Aquarium Core.

<p align="center">
  <img src=".github/readme/aquarium-tank.png" alt="A tank with its parts, each labeled with the part of Aquarium it stands for: the light is Aquarium Halo, the pump is serve and the Watcher, the filter is the bounds and the cleanup, the glass is the Glass Wall, the hatch is the Steward, the thermostat is the Regulator, the pipes are the Aquarium Gateways, and the fish are your program" width="100%">
</p>

### Cove and Reef side by side

| Part | Cove | Reef |
| --- | --- | --- |
| The Steward | holds the requests while the one web worker is busy or being renewed | hands each request to the web worker with the fewest open ones |
| The Watcher | watches every process | watches every process |
| The Regulator | fits jobs and caches, and renews the one web worker in a quiet moment | fits web workers, jobs and caches, from two web workers up to one per core |
| Writing to the internal databases | one queue: writes run in order, reads never wait | many writers at once, through sqlite-multiwriter |
| Documents | `dbm.sqlite3` from Python, written by every process, one after the other | TinyDB, written by the Scribe alone |
| Aquarium Halo | Halo 1 | Halo 1 and Halo 2 |
| The Glass Wall and the Aquarium Gateways | the same; the external database is a SQLite file | the same; the external database is PostgreSQL, MariaDB, MySQL or a SQLite file |
| Bounds and cleanup | the same | the same |
| Every change exactly once | the same | the same |

## How the parts sit in the container

**In Cove**, there is one web worker, and every process writes the databases itself, in one queue, and the
documents, one after the other under the lock of their file:

```mermaid
flowchart TB
    caller["browser"]
    terminal["terminal: docker exec … aquarium &lt;command&gt;"]
    subgraph container["one container"]
        serve["serve (PID 1): starts and restarts every process"]
        watcher["Watcher: watches every process, runs the Regulator"]
        steward["Steward: takes every request, holds it while the web worker is renewed"]
        web["the web worker: Granian with Django, up to 16 threads"]
        worker["worker process: jobs, schedules, upkeep"]
        jobs["job processes, one per job"]
        queue{{"write queue: one writer at a time"}}
        db[("core.sqlite and program.sqlite")]
        documents[("documents in dbm.sqlite3, one writer at a time per file")]
    end
    caller --> steward
    steward --> web
    terminal --> queue
    terminal --> documents
    serve --> watcher
    serve --> steward
    serve --> web
    serve --> worker
    worker --> jobs
    web --> queue
    worker --> queue
    jobs --> queue
    queue --> db
    web --> documents
    worker --> documents
    jobs --> documents
    watcher -. watches .-> web
    watcher -. watches .-> worker
    watcher -. watches .-> jobs
```

**In Reef**, there are several web workers, every process writes the databases at the same time, and the Scribe writes
the documents:

```mermaid
flowchart TB
    caller["browser, API client, AI agent"]
    terminal["terminal: docker exec … aquarium &lt;command&gt;"]
    subgraph container["one container"]
        serve["serve (PID 1): starts and restarts every process"]
        watcher["Watcher: watches every process, runs the Regulator"]
        steward["Steward: takes every request, sends it again if a worker ends"]
        web["web workers: Granian with Django, from two up to one per core"]
        worker["worker process: jobs, schedules, upkeep"]
        jobs["job processes, one per job"]
        scribe["Scribe: the sole writer of the documents"]
        db[("core.sqlite and program.sqlite, many writers at once")]
        documents[("documents in TinyDB")]
    end
    caller --> steward
    steward --> web
    terminal <--> db
    serve --> watcher
    serve --> steward
    serve --> web
    serve --> worker
    serve --> scribe
    worker --> jobs
    web <--> db
    worker <--> db
    jobs <--> db
    scribe --> documents
    watcher -. watches .-> web
    watcher -. watches .-> worker
    watcher -. watches .-> jobs
```

| Part | What it takes care of | Built on | How it is checked |
| --- | --- | --- | --- |
| **The Steward** (Cove, Reef) | takes every request, hands it to a free worker and holds it while none is free; sends it again if a worker dies mid-request, to the renewed web worker (Cove) or to another one (Reef) | Granian | [`test_steward.py`](tests/unit/entrypoints/web/test_steward.py), [`test_once.py`](tests/unit/entrypoints/web/test_once.py), the load test |
| **The Watcher** (Cove, Reef) | notices within seconds when a process ends or hangs, writes its stack traces to the log and ends it, and `serve` starts it again | Linux `pidfd`, a heartbeat, a watch on every request | [`test_watcher.py`](tests/unit/entrypoints/test_watcher.py), the end-to-end run of `serve` |
| **The Regulator** (Cove, Reef) | fits jobs and caches (Cove) or web workers, jobs and caches (Reef) to the cores and the memory the container currently has | the container's own cgroup | [`test_regulator.py`](variants/cove/tests/unit/platform/test_regulator.py) (Cove), [`test_regulator.py`](variants/reef/tests/unit/platform/test_regulator.py) (Reef), [`test_memory_regulator.py`](tests/unit/platform/test_memory_regulator.py) |
| **The write queue** (Cove) | every writer of the databases gets a turn, in order; a process that dies frees its place at once. Each file of documents has a lock of its own | file locks of the kernel | [`test_write_queue.py`](variants/cove/tests/unit/platform/test_write_queue.py), [`test_document_writer.py`](variants/cove/tests/unit/platform/test_document_writer.py) |
| **The Scribe** (Reef) | the sole writer of the program's documents; bundles the changes of all processes into one safe write per file | TinyDB | [`test_document_writer.py`](variants/reef/tests/unit/platform/test_document_writer.py) |
| **Aquarium Halo** (Cove, Reef) | cache levels that are never the only copy: Halo 1 in each process (Cove, Reef), Halo 2 for the whole container (Reef); version counters in the database keep every copy current; nothing is ever pickled | cachetools (Cove, Reef), diskcache on a tmpfs with a `Disk` class of its own (Reef) | [`test_cache.py`](tests/structure/test_cache.py), [`test_cache_disk.py`](tests/unit/platform/test_cache_disk.py) |
| **The Glass Wall** (Cove, Reef) | internal data (what the program needs to run) stays inside; external data (what the program works on) passes only through the Aquarium Gateways. The line follows what the data is for, not whose it is | Django's ORM inside, SQLAlchemy and fsspec outside | [`test_data_worlds.py`](tests/structure/test_data_worlds.py), the contract tests of each gateway |
| **Bounds and cleanup** (Cove, Reef) | keeps every internal table and folder within a stated bound of days or entries; external data is never touched | scheduled cleanup every ten minutes | [`test_internal_stores.py`](tests/structure/test_internal_stores.py), [`test_housekeeping.py`](tests/unit/platform/test_housekeeping.py) |

## Six things worth a closer look

### One queue, one SQLite file (Cove)

In Cove, the internal data lives in plain SQLite, the one Python brings along. SQLite lets one connection write at a
time, and left to itself, whoever waits tries again and again and may lose the race every time. So everyone who writes,
the web worker, the jobs and the command line, joins one queue. Each gets its turn, in order, and reads never wait. If
a process dies while it writes, the kernel lets go of its place, and SQLite rolls its unfinished change back.

A request that changes data joins the queue at its first write and usually has its turn for milliseconds. What takes
longer belongs in a job, which writes in short steps. Commits of the same moment wait for the disk together, and no
answer goes out before its change is on the disk. If the disk fails, the program refuses changes, repairs the database
as soon as the disk allows it, and takes changes again, without a restart. That is enough for a few users, needs no extension and keeps the memory small. The same load test as for
Reef runs against the finished image, with one web worker. For a program that many people use at once there is Reef.

### Many writers, one SQLite file (Reef)

In Reef, the internal data lives in SQLite, and every process writes at the same time: the web workers, the jobs and the
command line. That works through [sqlite-multiwriter](https://github.com/sqliteai/sqlite-multiwriter), an extension
for SQLite. Each transaction works on a snapshot of its own. If two of them touch the same page, the one that commits
later fails and simply runs again as a whole.

The extension itself is used as its authors publish it, but for [one small patch](docs/build.md#self-provided-packages):
with it, every process gives back the disk space of the extension's old log files, a reader cannot take one of these
files for another, the extension works with SQLite 3.55.0, a small change no longer writes hundreds of kilobytes to the
disk, and a database opens again after a process was killed at the wrong moment. Every other limit or problem it had for
this kind of program I solved with code of my own around it and tested the result: a database backend that runs a whole
transaction again after a conflict, a version check on every startup, and the Steward and the Watcher around it. I have
done the same for the other packages. Where a package falls short, Aquarium's own code around it closes the gap, with
tests. That is what the label Aquarium Edition in the tech stack stands for. Only where that is not enough do I change
the package itself, if its license allows it.

SQLite with several writers in continuous operation is a fair thing to doubt, so the verify and full gates run a load
test against the finished image: 16 users on one web worker (Cove) or two (Reef), with reads, writes and backups mixed,
for 10 seconds with the test package `standard` and 30 seconds with `heavy` and `complete`. It fails on any server
error, on a job that ran twice and on a lost event.

Measured with two web workers (Reef):

| Architecture | Requests per second | 95th percentile of the slowest kind of request |
| --- | --- | --- |
| x86-64 | 201 | 0.38 s |
| ARM64 | 227 | 0.43 s |

These figures come from my machines, and yours will differ. Take them as a description of the method, not as a promise.
The method and its limits are in [docs/operations.md](docs/operations.md#load-test). There is no fallback to plain
SQLite: the image builds the extension for its own SQLite version, and on every startup, the program checks that the
pair is the tested one.

### Every change exactly once

Processes end. An update restarts the container, the kernel ends a worker that uses too much memory, a NAS reboots. The
Steward gives every request an ID, and a request that changes data stores its response in the same transaction as its
change. If a worker dies mid-request, the Steward sends the request to another worker (Reef), or to the new one that
takes its place (Cove). If the change was already made, the caller gets the stored response and nothing runs twice. The
caller only waits a little longer.

The command line works the same way: a command that is killed halfway is started again by its parent process with the
same ID and shows the result it already stored.

### The cache never uses pickle

Halo 1, the cache inside each process, keeps bytes and does without pickle (Cove, Reef). For Halo 2, the cache the
processes share (Reef), that takes more work.

Many Python caches store their entries with pickle, and diskcache does so for everything that is not plain text, bytes
or a number. Reading a pickle can run code, so whoever can write into the cache's files could run code in the program.

Aquarium uses diskcache without that part. Halo 2 stores through a class of its own, `SafeJSONDisk`, which replaces all
four methods in which diskcache pickles and unpickles: entries are JSON or raw numbers, nothing else. An entry of any
other kind is refused before anything in it is loaded, then removed and counted. Halo 1 inside each process keeps bytes
and does without pickle too. Tests read the installed diskcache itself, so an update that unpickles in a new place
stops the gates, and no other code may use diskcache past this class.

### It fits itself to your machine

A small NAS shares little memory among many containers, a server has cores to spare, and the same machine is busy one
hour and idle the next. A fixed amount of everything is wrong for all of them. So the Regulator measures every second.
It gives the jobs the cores the web does not need, and gives every cache a budget so that memory use stays between 75%
and 80% of the limit (Cove, Reef). The web has one worker, which is renewed in a quiet moment when it has grown too
large (Cove), or from two up to one per core, as the load asks for them (Reef).

If memory still runs short, the program steps down in stages, two (Cove) or three (Reef), instead of being killed by
the kernel at some arbitrary moment. Without a memory limit, it yields to the other services on the host first. There is
nothing to tune. Docker's own limits and the optional caps are all there is: one for the jobs (Cove, Reef) and one for
the web workers (Reef).

### Nothing grows unchecked

Every internal table and folder has a stated bound: a number of days, a number of entries, or both. A cleanup every
ten minutes enforces it, and a structural test refuses a new table that has none. External data, the data your
program works on, is never touched by it. The idea is simple: after a year, the program should run as it did on its
first day.

More on all of this: [docs/architecture.md](docs/architecture.md), [docs/data.md](docs/data.md) and
[docs/operations.md](docs/operations.md). When a part refuses to start, the message names why, and
[docs/troubleshooting.md](docs/troubleshooting.md) names what helps.

Back to the [README](README.md).
