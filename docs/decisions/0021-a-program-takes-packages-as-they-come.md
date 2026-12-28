# ADR 0021: A program takes packages as they come

Status: accepted · Decided by: owner · Related: STK-06, STK-08, REL-03, ADR 0011, ADR 0018

## Context

[ADR 0018](0018-change-a-package-when-a-fix-around-it-is-not-enough.md) lets a package be changed inside, and gave the
programs built with Aquarium the same rule. Their agents could also provide packages themselves, among them unmaintained
or early ones and pieces from unofficial places. Aquarium reviews every such package and keeps it current. In a program
nobody does that.

## Decision

Aquarium itself goes on by ADR 0018. In a program, an agent takes only packages that are maintained and work, from
PyPI, npm, the Debian snapshot or the maker's own release, preferably with a checksum, and closes a gap with code
around them. It never changes a package inside, takes one from another place, takes an unmaintained one or provides one
itself on its own, and never suggests it.

When the user asks for it with one named package, the agent says once what it means and does it the safe way STK-08
describes. The instruction holds for that package alone.

## Why

A patch or an abandoned package is a duty for years: someone has to follow the security reports and carry the change
into each new version. An agent that finishes its task does not take on that duty. The user can, and then it is their
decision, taken knowingly.

## Rejected alternatives

- The same rule for Aquarium and for programs: it leaves patched packages in programs whose users do not know of them.
- Forbid it altogether: the program belongs to the user, and a special package can be worth the effort to them.
- Let the agent propose it: a proposal from the agent is taken as advice, and the risk with it.

## Consequences

What Aquarium ships, `sqlite-multiwriter` with its patch included, is used in every program as it comes. A program that
already changed or provides a package keeps it; the agent names it at the next package update and proposes the way back.
