---
name: aquarium-cove
description: "What makes a program Aquarium Cove, the light variant for a few users: one web worker with 16 threads, SQLite with one writer at a time behind a write queue, documents in SQLite's key-value store, one cache level, an external database only as a SQLite file, no access from outside; what that asks of new code, which passages of the other skills do not apply, and when the program has outgrown it. Use when: the program is Aquarium Cove (variant in config/build/targets.toml) and a plan, a write transaction, a document, a cache, a job or a number of processes is decided; another skill names a part this variant lacks; the user asks for many users, more workers, MCP, API tokens or a database server. Not for: the rules every variant shares (the skill of the area), the choice of a variant for a new program (aquarium-planning)."
license: MIT
metadata:
  version: "1.6.0"
  author: "Andreas Manz [unclefish870]"
---

# aquarium-cove (pointer)

The skill `aquarium-cove` lives in `.agents/skills/aquarium-cove/`. Read `.agents/skills/aquarium-cove/SKILL.md` now and follow it,
including the files it names.

Do not add rules here.
