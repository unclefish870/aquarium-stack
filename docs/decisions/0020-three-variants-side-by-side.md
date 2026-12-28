# ADR 0020: Three variants side by side in one repository

Status: accepted · Decided by: owner · Related: BLK-03, REL-12, SET-05, ADR 0014, ADR 0015

## Context

Aquarium is to come in three sizes: Cove, Reef and Atoll. They share the rules, the interface, the modules and most of
the platform code. They differ in how a program keeps its data and in how many processes it runs. A fix in one of them
has to reach the others, now and in years, and a program made from one must not carry code of another.

Of the 532 Python files in `src/app`, about ten do something different in each size. A few dozen more differ in single
lines.

## Decision

- All variants live in this repository and are of equal rank. What they share lies once at its normal place.
  `variants/<name>/` holds only what one variant has for itself, under the path it has in a project. Every file lies at
  exactly one place.
- Python reads both source folders as one package. Nothing is copied, laid over or generated to work in the template.
- The yardstick for sharing: once, as long as no variant gives anything up for it. Where sharing would make one slower,
  larger or harder to read, or leave code in it that it does not use, each variant has a file of its own. A program
  shows no line of another variant's code.
- What exists once and is for every variant has a neutral name; each variant gives it its own name if it needs one
  (`renames` in `config/build/blocks.toml`).
- `variants/parts.toml` registers every part the variants have for themselves. A change to one of them stops the gates
  until the others have it too, or until the maintainer confirms the exception with a reason. A search from the changed
  code finds the other places a fix concerns, whatever its issue names.
- A released variant changes only with an issue. Reef keeps the files of its last release, apart from those changes.
- What not every variant has is a part in `config/build/blocks.toml`: `[part.<name>]` names the variants that have it,
  with its files, marked lines, packages and texts; a building block names them the same way. Nobody chooses a part.
- The setup moves the chosen variant to its normal place and removes exactly what that register gives to others. It
  searches for nothing: tests with a made-up variant that has none of the parts prove that the register is complete.
- The update of an existing project lays out Aquarium's code before and after, as that project has it, as two commits
  that Git merges into the project (`scripts/update_standards code`, REL-12).

## Why

- A shared file cannot drift apart. For what cannot be shared, the register does what discipline alone does not do
  over years.
- With each file at one place, there is no question which copy is the true one, and an editor, a search and a type
  checker work as in any repository.
- Taking apart working code only to share more of it would bring new errors into every variant.

- Cove and Reef write in different ways, so they have a write path each. In Reef several processes write at the same
  time, and a commit that lost runs again. In Cove everyone who writes stands in one queue, first come, first served,
  over all processes. SQLite has no such queue: who waits for its lock asks again after a pause, and a busy program can
  keep one waiting for good. The packages looked at order the threads of one process, not several processes, so the
  queue is code of its own ([`write_queue.py`](../../variants/cove/src/app/platform/write_queue.py)).
- A commit in Cove waits for the disk, but one wait serves the commits of all threads that are ready
  ([`shared_sync.py`](../../variants/cove/src/app/platform/shared_sync.py)). With 16 threads at once a change took 8.5
  instead of 29.8 milliseconds. No answer goes out before its change is on the disk; after a failure of the disk every
  change is refused until the database is written anew and checked.

## Rejected alternatives

- **A repository per variant.** Every fix would have to be carried over by hand, and nothing would notice a forgotten
  one.
- **Reef at the normal place, the others as differences to it.** Cove would depend on code it does not have, and every
  change to Reef could break it unseen.
- **A folder that Git ignores, in which a tool puts the variant together.** Two truths: the file someone edits is not
  the file that is kept.
- **Everything three times.** The same fix in more than a thousand files.
- **Everything once.** Code with branches for three products, taken apart and put together again at a high risk.

## Consequences

- The folders both source roots have in common carry no `__init__.py`; the tests check it.
- A new variant starts with its section in `blocks.toml` and its files in every part of the register
  ([development.md](../development.md#variants)).
- Documents and rules are shared too: they speak of every variant or mark the lines of one.
- The template's folder as it lies there runs as Reef. Every other variant is checked in a copy outside the repository
  that is settled on it, by the same code as the setup (`scripts/maintain/in_variant.py`).
- Cove, the second variant, first shared more with Reef than fitted both; it was taken apart again before its release.
  What each does in its own way sits behind functions both offer, so no shared module asks which variant it is in.
