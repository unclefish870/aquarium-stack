# Aquarium Cove

**English** · [Deutsch](README.de.md)

The light one of the [Aquarium family](../../README.md#which-one-suits-you). It is made for small programs with a few
users, such as a notebook, a calendar or a tool for one task, and for machines that share their memory among many
containers.

What every variant of Aquarium brings, from Aquarium Core to the rules for your agent, is in the
[README of the family](../../README.md). This page only says what makes Cove what it is.

## What makes it Cove

| What | How Cove does it | Read more |
| --- | --- | --- |
| **One web worker** | exactly one process answers the requests, with up to 16 threads, and every job runs in a process of its own; the web worker is renewed in a quiet moment, and requests arriving in the meantime wait briefly instead of failing | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **One writer at a time** | every write to the internal databases, which are plain SQLite, joins one queue and runs in order; reads never wait | [docs/data.md](../../docs/data.md) |
| **Documents in SQLite** | information without a fixed structure lies in `dbm.sqlite3`, the key-value store on SQLite that Python brings along; a backup holds it as readable JSON | [docs/data.md](../../docs/data.md#documents) |
| **One level of cache** | Aquarium Halo has one level here: Halo 1 keeps what is read often in the memory of the process; with a single web worker there is nobody to share a Halo 2 with | [docs/architecture.md](../../docs/architecture.md#caches-aquarium-halo) |
| **A small footprint** | about 450 MB of memory at rest without optional building blocks; it can rise a little with them, and it rises with the load; recommended for a container with less than 1.5 GiB of memory | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **An external database in a file** | a SQLite file on a local disk for the working data, if you want one | [docs/installation.md](../../docs/installation.md#external-database) |
| **Access on the spot** | people use the web interface, scripts and AI agents the command line on the machine; access tokens, OAuth clients and MCP from outside are part of Reef | [docs/cli.md](../../docs/cli.md) |
| **An upper limit of your own** | `JOBS_MAX_PARALLEL` in `.env`, which every variant has, caps the jobs that run at a time, down to one; the web worker needs no cap, since there is only one | [docs/configuration.md](../../docs/configuration.md) |
| **A way up** | when your program outgrows Cove, a tool moves it to Reef with your code, and a backup brings the data | [docs/installation.md](../../docs/installation.md#moving-to-a-larger-variant) |

The interface, the jobs and schedules, the modules, the sign-in, the backup, the rules and the tests are the same as in
every variant.

## When another one will suit you better

- **[Aquarium Reef](../reef/README.md)**, when many people use the program at once, when scripts or AI agents are to
  reach it from outside, or when the working data lies in PostgreSQL, MariaDB or MySQL. It is recommended for a
  container with at least 1.5 GiB of memory.
- **Aquarium Atoll**, when the work needs a GPU or several containers of your own. It is planned.

If you are not sure, start with Cove: it can move to Reef later, but not the other way around.

## Start with it

The [quickstart](../../README.md#quickstart) leads you from the button **Use this template** to the first conversation
with your agent, which asks you which variant your program will be and recommends one. In your project this folder is
gone, its files lie in their places among the others, and your program's About page names the variant.

If you develop Aquarium itself: what lies in this folder, and how the variants share the rest, is in
[docs/development.md](../../docs/development.md#variants).
