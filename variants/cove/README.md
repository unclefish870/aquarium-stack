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
| **One web worker** | exactly one process answers the requests, with up to 16 threads; it is renewed in a quiet moment, and requests that come meanwhile wait a little instead of failing | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **One writer at a time** | whoever writes to the internal databases stands in one queue and gets its turn in order; whoever reads never waits | [docs/data.md](../../docs/data.md) |
| **Documents in SQLite** | information without a fixed structure lies in SQLite's own key-value store, which Python brings along; a backup holds it as readable JSON | [docs/data.md](../../docs/data.md#documents) |
| **One level of cache** | Aquarium Halo keeps what is read often in the memory of the process; with a single web worker there is nobody to share it with | [docs/architecture.md](../../docs/architecture.md#caches-aquarium-halo) |
| **An external database in a file** | a SQLite file on a local disk for the working data, if you want one | [docs/installation.md](../../docs/installation.md#external-database) |
| **A way up** | when your program outgrows Cove, a tool moves it to Reef with your code, and a backup brings the data | [docs/installation.md](../../docs/installation.md#moving-to-a-larger-variant) |

The interface, the modules, the sign-in, the backup, the rules and the tests are the same as in every variant.

## When another one will suit you better

- **[Aquarium Reef](../reef/README.md)**, when many people use the program at once, when scripts or AI agents are to
  reach it from outside, or when the working data lies in PostgreSQL, MariaDB or MySQL.
- **Aquarium Atoll**, when the work needs a GPU or several containers of your own. It is planned.

If you are not sure, start with Cove: it can move to Reef later, never the other way.

## Start with it

The [quickstart](../../README.md#quickstart) leads you from the button **Use this template** to the first conversation
with your agent, which asks you which variant your program becomes and recommends one. In your project this folder is
gone, its files lie in their places among the others, and your program's About page names the variant.

If you develop Aquarium itself: what lies in this folder, and how the variants share the rest, is in
[docs/development.md](../../docs/development.md#variants).
