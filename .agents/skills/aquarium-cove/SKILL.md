---
name: aquarium-cove
description: "What makes a program Aquarium Cove, the light variant for a few users: one web worker with 16 threads, SQLite with one writer at a time behind a write queue, documents in SQLite's key-value store, one cache level, an external database only as a SQLite file, no access from outside; what that asks of new code, which passages of the other skills do not apply, and when the program has outgrown it. Use when: the program is Aquarium Cove (variant in config/build/targets.toml) and a plan, a write transaction, a document, a cache, a job or a number of processes is decided; another skill names a part this variant lacks; the user asks for many users, more workers, MCP, API tokens or a database server. Not for: the rules every variant shares (the skill of the area), the choice of a variant for a new program (aquarium-planning)."
license: MIT
metadata:
  version: "1.5.0"
  author: "Andreas Manz [unclefish870]"
---

# aquarium-cove

This program is Aquarium Cove: the same interface, modules, rules, security and tests as every variant of the family,
on a lighter core for a few users and little memory. The other skills hold unchanged, except for what stands here.
`aquarium-main` comes first: precedence, the binding rules summary and the map of all skills are there.

Three things matter most:

1. **Everybody writes in one queue.** A write transaction that takes long holds up the whole program. Keep it short.
2. **One web worker answers everything.** What takes long is a job, never a request.
3. **What Cove lacks is not rebuilt.** A wish for it is a sign that the program needs the larger variant.

## 1. What is different

| Area | In Cove | Rule, code |
| --- | --- | --- |
| Web workers | exactly one, up to 16 threads, four short requests at once; the others wait at the Steward | UI-02, CTR-16, `platform/capacity.py` |
| Renewal of the web worker | in a quiet moment: the old one ends first, then the new one starts; the Steward holds the requests | CTR-16, `platform/regulator.py` |
| Internal databases | SQLite of the bundled Python in WAL mode; every write transaction waits for its turn, then `BEGIN IMMEDIATE`; a request joins the queue at its first write | DAT-11, `platform/write_queue.py`, `platform/once_run.py` |
| The disk | commits of the same moment wait for it together; after a failure every change is refused until the program has repaired the database itself | DAT-14, `platform/shared_sync.py`, `platform/disk_repair.py` |
| Documents | `dbm.sqlite3`, one file `<group>.dbm` per group; every process writes itself, one after the other | DAT-07, `platform/documents.py` |
| Caches | Aquarium Halo with one level, Halo 1 in each process; the sessions and the counts of the API calls live there, in the one web worker | DAT-18 |
| External database (block `external-db`) | a SQLite file on a local disk, nothing else | DAT-13 |
| Access from outside | none: no tokens, no OAuth clients, no MCP; the API answers the session of the Vue app only | UI-18 |

## 2. What it asks of new code

- **Prepare, then write,** in a request as well. Read, check rights, read files, run tools and compute first; the
  first write takes the turn, and nobody else writes until the answer. Nothing after it waits for the network, a file or
  a lock of its own.
- **A request may run twice.** When someone else saved between its first read and its first write, it is rolled back
  and runs again. What reaches outside the two internal databases, a row in the external database too, comes after the
  commit (`transaction.on_commit()`), as in every variant. Documents, uploads and the local file gateway take care of
  it themselves (`platform/lost_tries.py`).
- **Many rows in batches,** each a short transaction of its own (about two seconds of work at most, DAT-11), so that
  the web gets its turn between them.
- **What would take more than a moment is `queued`** (DAT-10): four long requests hold every place for short ones, while
  a job runs in a process of its own. `long` in the catalog is for a command that waits for someone outside.
- **State still belongs in the database** (ARC-01). That only one web worker runs is no reason for a dictionary in a
  module: the worker is renewed every day, and jobs and the command line are other processes.
- **Never open the file of a database or of documents yourself,** also not to copy, hash or look at it: closing it drops
  the locks SQLite holds for the process. Use `platform/documents.py`, the ORM, and a backup for a copy.
- **No second worker, no second writer process, no other engine.** The numbers in `platform/capacity.py` and
  `platform/regulator.py` are measured constants, never settings.

## 3. What other skills say that does not apply

Skills explain parts that only some variants have. In Cove, skip what they say about these:

| Named there | Why it is not here |
| --- | --- |
| `WEB_MAX_WORKERS`, also in the templates for a deployment, `web.max_workers`, adding and draining web workers by the load | there is exactly one |
| Halo 2, the rack cache, `/run/aquarium/cache`, `cache_not_tmpfs`, emptying it before a restore | with one web worker there is nobody to share a cache with, so its Halo 1 also holds the sessions |
| a large `/dev/shm`: `shm_size: 1g`, `--shm-size`, `shm_too_small` | it holds only empty lock files; Docker's own 64 MiB are enough |
| PostgreSQL, MariaDB, MySQL, `DB_HOST`, `db_password` | the external database is a SQLite file |
| the block `external-access`, MCP, port 8081, access tokens, Swagger UI | the block is not offered |
| stage 2 of the memory emergency mode | there is no second web worker to take |

## 4. When the program outgrows it

Signs: many people write at the same moment and wait; `database_busy` in the events; the memory or the one core of the
web worker is full while the machine has room; the user needs access from outside or a database server. Then:

1. Measure first (QUA-08): a slow query or a long transaction is fixed, not moved.
2. If the need stays, say it plainly and recommend the move to Aquarium Reef. It is a decision of the user.
3. The interface, the modules, the accounts and the data stay: a backup made here restores there. The way is in
   `docs/installation.md`, "Moving to a larger variant" (`scripts/update_standards variant reef`). Back to Cove there is
   no way.
4. The move is a milestone of its own on its own branch, never mixed with new functions. Each file Git marks as changed
   on both sides is shown to the user with both sides; the project's change stays where it still applies. It is done
   when `scripts/gates full` is green and a real backup of the program was restored into it.

Never rebuild a missing part by hand: a home-made token, a second worker or a driver for a server has none of the tests
the larger variant brings.

## 5. Before "done"

- [ ] No write transaction waits for a file, a tool or a service.
- [ ] What may take long is a job with items.
- [ ] Nothing opens a database or a file of documents past the platform.
- [ ] No part from §3 was planned, promised or rebuilt.
