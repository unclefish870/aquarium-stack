---
name: aquarium-reef
description: "What makes a program Aquarium Reef, the variant for mid-sized programs in one container: two web workers and more by the load, many writers at once through sqlite-multiwriter, documents in TinyDB written by the Scribe, two cache levels, external databases on PostgreSQL, MariaDB, MySQL or in a SQLite file, access from outside as a building block; what that asks of new code. Use when: the program is Aquarium Reef (variant in config/build/targets.toml, or no such line) and a plan, a write transaction, a document, a cache, or a number of processes is decided; a commit lost against another one; the user asks for several containers or a GPU. Not for: the rules every variant shares (the skill of the area), the choice of a variant for a new program (aquarium-planning)."
license: MIT
metadata:
  version: "1.6.1"
  author: "Andreas Manz [unclefish870]"
---

# aquarium-reef

This program is Aquarium Reef: one container with many processes for a mid-sized program. The other skills hold
unchanged; this one gathers what only Reef does. `aquarium-main` comes first: precedence, the binding rules summary and
the map of all skills are there.

Three things matter most:

1. **A transaction may run twice.** Everybody writes at the same time, and a commit that lost runs again as a whole.
2. **Any worker may answer the next request.** Nothing one of them keeps in memory holds for the others.
3. **The number of processes is the Regulator's.** No code and no setting depends on it.

## 1. What is different

| Area | In Reef | Rule, code |
| --- | --- | --- |
| Web workers | from two to one per usable core by the load, each with up to 32 threads; `WEB_MAX_WORKERS` lowers the most, never below two | UI-02, CTR-16, `platform/capacity.py` |
| Jobs at a time | from two to 16 by the cores and the memory; `JOBS_MAX_PARALLEL` lowers the most, never below two | DAT-10, `modules/jobs/application/slots.py` |
| Internal databases | SQLite with sqlite-multiwriter: every process writes at the same time on a snapshot of its own; no fallback to plain SQLite | DAT-11, DAT-14, `platform/database_engine.py` |
| Documents | TinyDB, one file `<group>.tinydb` per group, read in every process, written only by the Aquarium Scribe | DAT-07, `platform/documents.py`, `platform/document_writer.py` |
| Caches | Aquarium Halo with two levels: Halo 1 in each process, Halo 2 for the whole container | DAT-18 |
| External database (block `external-db`) | PostgreSQL, MariaDB, MySQL or a SQLite file | DAT-13 |
| Access from outside | the block `external-access`: tokens, OAuth clients, MCP, the API page | UI-18, MCP-05, `aquarium-external-access` |

## 2. What it asks of new code

- **Write inside `retrying()`** and let nothing but the database happen there: a mail, a file or a message goes after
  the loop or into `transaction.on_commit()`, or it happens once per try (DAT-11).
- **No hot row.** Two transactions on the same page conflict. A counter every request raises is kept in memory and
  written in batches (DAT-18).
- **A document is changed through the document writer,** with the version it was read at when somebody may have changed
  it meanwhile; never through TinyDB itself (DAT-07).
- **What must hold for every worker** is in the database or in Halo 2, which takes JSON and raw numbers only.
- **The pair of extension and SQLite is fixed** in `config/build/targets.toml`; another SQLite stops the start. It
  changes only with a standards update that tested it, except for a temporary security fix (`aquarium-packages`).

## 3. When it is not enough

A GPU, a second machine or several containers of the program itself are beyond Reef. Say so plainly before anything is
built, and look with the user for a service beside the program that does that part (UI-20). Never start a second
container on the same `/config`.

## 4. Before "done"

- [ ] Nothing in a transaction would do harm when it runs twice.
- [ ] No new table has a row that every request writes.
- [ ] No module-level state decides an answer.
