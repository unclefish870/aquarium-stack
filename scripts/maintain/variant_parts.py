#!/usr/bin/env python3
"""The parts each variant has for itself, and that a change to one reaches the others.

What Cove, Reef and Atoll share lies once in the repository. `variants/parts.toml` names every part
a variant has for itself, with the reason; `variants/confirmed.json` holds the checksums the parts
had when they last fitted together. As soon as two variants have a part, a change to it in one of
them is a problem until the others changed as well or the change is confirmed as that variant's
alone, with the reason. The marked lines of a shared file are such a part too, under the name of
the file, also when only one variant has any. A file every variant has alike is a problem as well:
it is no variant's own and belongs to what they share.

A function two variants have alike in a file of their own is a twin: when it no longer is the same,
the problem names it, and a confirmation needs a reason even if every variant changed.

    python3 scripts/maintain/variant_parts.py check
    python3 scripts/maintain/variant_parts.py count
    python3 scripts/maintain/variant_parts.py confirm NAME [--why REASON]
    python3 scripts/maintain/variant_parts.py confirm --every --why REASON

A test of the template runs `check` in every gate, so neither a push nor a merge gets past it. Only
the maintainer confirms: `guard_command.py` refuses the command to an agent.
"""

import argparse
import ast
import hashlib
import json
import sys
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import prune  # noqa: E402 - scripts/ is on the path only now

ROOT = Path(__file__).resolve().parents[2]
PARTS = Path("variants/parts.toml")
CONFIRMED = Path("variants/confirmed.json")
# What the register of a part holds besides the files of the variants.
_WORDS = frozenset({"name", "reason"})
WHY = "why"
# In a confirmed part: the functions two variants have under one name, but not alike.
APART = "apart"
# Before a line of old code that may stay elsewhere (affected_places.py), in place of a part.
LEFT = "old code: "
# Written from the skills, whose own marked lines are parts already.
_GENERATED = "chat/knowledge-"


def read_parts(root: Path) -> list[dict[str, Any]]:
    """The parts of `variants/parts.toml`."""
    parts: list[dict[str, Any]] = tomllib.loads((root / PARTS).read_text("utf-8")).get("part", [])
    return parts


def read_confirmed(root: Path) -> dict[str, dict[str, Any]]:
    """By part: the checksum of each variant when they last fitted together, and the reason."""
    found: dict[str, dict[str, Any]] = json.loads((root / CONFIRMED).read_text("utf-8"))
    return found


def own_files(root: Path) -> dict[str, dict[str, str]]:
    """By variant: the files that are its alone, by the path they have in a project."""
    manifest = prune.load_manifest(root)
    found: dict[str, dict[str, str]] = {name: {} for name in prune.variant_names(manifest)}
    for file in prune.repo_files(root):
        owner = prune.file_owner(manifest, file) or ""
        kind, _, variant = owner.partition(".")
        if kind == "variant" and (root / file).is_file():
            found[variant][prune.placed(file)] = file
    return found


def _checksum(contents: Iterable[bytes]) -> str:
    whole = hashlib.sha256()
    for content in contents:
        whole.update(hashlib.sha256(content).digest())
    return whole.hexdigest()


def functions(text: str) -> dict[str, str]:
    """By its name within its class: the code of each function, without docstring and comments."""
    found: dict[str, str] = {}
    waiting: list[tuple[str, ast.stmt]] = [("", node) for node in ast.parse(text).body]
    for lead, node in waiting:  # a class adds its own at the end
        if isinstance(node, ast.ClassDef):
            waiting += [(f"{lead}{node.name}.", inner) for inner in node.body]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if ast.get_docstring(node, clean=False) is not None:
                node.body = node.body[1:]
            name = lead + node.name  # a property and its setter share one
            found[name] = found.get(name, "") + ast.dump(node)
    return found


def apart(root: Path) -> dict[str, list[str]]:
    """By part: the functions that two variants have under one name, but not alike."""
    files = own_files(root)
    found: dict[str, list[str]] = {}
    for part in read_parts(root):
        listed = [place for name in files for place in part.get(name, []) if place in files[name]]
        for place in sorted({place for place in listed if place.endswith(".py")}):
            codes = [
                functions((root / own[place]).read_text("utf-8"))
                for own in files.values()
                if place in own
            ]
            names = {name for code in codes for name in code}
            found.setdefault(part["name"], []).extend(
                f"{place} {name}"
                for name in sorted(names)
                if len({code[name] for code in codes if name in code}) > 1
            )
    return found


def owners(manifest: dict[str, Any]) -> dict[tuple[str, str], frozenset[str]]:
    """By marker that not every variant keeps: the variants that keep what it marks."""
    names = frozenset(prune.variant_names(manifest))
    found = {("variant", name): frozenset({name}) for name in names}
    lacking = {name: prune.lacking(manifest, name).parts for name in names}
    for part in manifest.get("part", {}):
        having = frozenset(name for name in names if part not in lacking[name])
        if having != names:
            found["part", part] = having
    return found


def marked(text: str, of: dict[tuple[str, str], frozenset[str]]) -> dict[str, str]:
    """By variant: its marked lines in a shared text, without the lines around them.

    Args:
        text: The text of the file.
        of: The variants of each marker (`owners`).
    """
    names = frozenset().union(*of.values())
    found: dict[str, list[str]] = {}
    inside: list[tuple[str, str]] = []
    for line in text.splitlines():
        tags = [(action, tag) for action, tag in prune.markers_in(line) if tag in of]
        inside += [tag for action, tag in tags if action == "begin"]
        having = {name for tag in (*inside, *(tag for _, tag in tags)) for name in of[tag]}
        if (part := prune.instead_of(line)) and ("part", part) in of:
            having |= names - of["part", part]
        for name in having:
            found.setdefault(name, []).append(line.rstrip())
        inside = [tag for tag in inside if ("end", tag) not in tags]
    return {name: "\n".join(lines) for name, lines in found.items()}


def checksums(root: Path) -> dict[str, dict[str, str]]:
    """By part that two variants or more have, or shared file with marks: each one's checksum."""
    files = own_files(root)
    found: dict[str, dict[str, str]] = {}
    for part in read_parts(root):
        found[part["name"]] = {
            name: _checksum((root / files[name][place]).read_bytes() for place in sorted(places))
            for name in files
            if (places := [place for place in part.get(name, []) if place in files[name]])
        }
    own = {file for listed in files.values() for file in listed.values()}
    of = owners(prune.load_manifest(root))
    for file in prune.repo_files(root) if len(files) > 1 else []:
        if file in own or file.startswith(_GENERATED):
            continue
        if (text := prune.read_text(root / file)) is None:
            continue
        if lines := marked(text, of) if "aquarium:" in text else {}:
            found[file] = {name: _checksum([lines.get(name, "").encode()]) for name in files}
    return {name: sums for name, sums in found.items() if len(sums) > 1}


def register_problems(root: Path) -> list[str]:
    """What the register lacks: a file, a reason, or a variant's word about a part."""
    files, parts = own_files(root), read_parts(root)
    variants = prune.load_manifest(root)["variant"].values()
    neutral = {name for entry in variants for name in entry.get("renames", {})}
    problems = []
    listed: dict[str, list[str]] = {name: [] for name in files}
    for part in parts:
        label = f"{PARTS}: {part.get('name', '?')!r}"
        if not str(part.get("reason", "")).strip():
            problems.append(f"{label} has no reason")
        problems += [f"{label} names no files of {name}" for name in files if name not in part]
        problems += [f"{label}: no variant {key}" for key in part.keys() - _WORDS - files.keys()]
        for name in files:
            listed[name] += part.get(name, [])
    for name, places in listed.items():
        problems += [
            f"{PARTS}: {place} of {name} is in no part"
            for place in sorted(files[name].keys() - set(places) - neutral)
        ]
        problems += [
            f"{PARTS}: {name} has no file {place}"
            for place in sorted(set(places) - files[name].keys())
        ]
        problems += [
            f"{PARTS}: {place} of {name} is in two parts"
            for place in sorted({place for place in places if places.count(place) > 1})
        ]
    return problems


def shared_problems(root: Path) -> list[str]:
    """The files every variant has with the same content: they belong to what is shared."""
    files = own_files(root)
    if len(files) < 2:  # noqa: PLR2004 - a second variant
        return []
    everywhere = set.intersection(*(set(places) for places in files.values()))
    return [
        f"{place} is the same in every variant: move it to its normal place and take it out of "
        f"{PARTS} and {prune.MANIFEST_PATH}"
        for place in sorted(everywhere)
        if len({(root / places[place]).read_bytes() for places in files.values()}) == 1
    ]


def parity_problems(root: Path) -> list[str]:
    """The parts that changed in a variant since all of them last fitted together."""
    confirmed, problems = read_confirmed(root), []
    now, differing = checksums(root), apart(root)
    for part in open_parts(root):
        if (sums := now.get(part)) is None:
            continue
        before = confirmed.get(part, {})
        changed = sorted(name for name in sums if before.get(name) != sums[name])
        others = sorted(sums.keys() - set(changed)) or ["none"]
        problems.append(
            f"{part}: changed in {', '.join(changed)}, unchanged in {', '.join(others)}. Bring "
            "the change to the others, or say why it is this variant's alone, then: "
            f'scripts/dev python3 scripts/maintain/variant_parts.py confirm "{part}"'
        )
        if new := _new_apart(before, differing.get(part, [])):
            problems.append(f"{part}: no longer the same in every variant: {', '.join(new)}")
    problems += [
        f"{CONFIRMED}: {part} is no part of two variants any more; confirm it to take it out"
        for part in sorted(confirmed.keys() - now.keys())
        if not (part.startswith(LEFT) and stands(root, part))
    ]
    return problems


def _new_apart(before: dict[str, Any], differing: list[str]) -> list[str]:
    """The functions that differ now, but did not when the part was confirmed."""
    return [name for name in differing if name not in before.get(APART, [])]


def left(block: list[str]) -> str:
    """The name of old code that stays elsewhere: its first line, and a checksum of all of it."""
    return f"{LEFT}{block[0]} ({hashlib.sha256(chr(10).join(block).encode()).hexdigest()[:8]})"


def stands(root: Path, name: str) -> bool:
    """Whether any file outside the register still has the first line of old code (`left`)."""
    line = name.removeprefix(LEFT).rpartition(" (")[0]
    texts = (prune.read_text(root / file) or "" for file in prune.repo_files(root))
    return sum(line in text for text in texts) > 1


def open_parts(root: Path) -> list[str]:
    """The parts `check` names: changed since they were confirmed, or no part any more."""
    confirmed, now = read_confirmed(root), checksums(root)
    changed = [
        part
        for part, sums in now.items()
        if sums != {k: v for k, v in confirmed.get(part, {}).items() if k not in {WHY, APART}}
    ]
    gone = confirmed.keys() - now.keys()
    return changed + sorted(part for part in gone if not part.startswith(LEFT))


def confirm(root: Path, parts: list[str], why: str) -> None:
    """Records that the variants of each part fit together as they are now.

    Raises:
        ValueError: A part is unknown, or `why` is empty although only some of its variants
            changed or a function is no longer the same in all of them.
    """
    confirmed, now, differing = read_confirmed(root), checksums(root), apart(root)
    why = why.strip()
    for part in parts:
        if part in now:
            confirmed[part] = _fitting(
                part, confirmed.get(part, {}), now[part], differing.get(part, []), why
            )
        elif part.startswith(LEFT) and part not in confirmed:
            if not why:
                raise ValueError(f"{part}: say why it stays with --why")
            confirmed[part] = {WHY: why}
        elif confirmed.pop(part, None) is None:
            raise ValueError(f"{part!r} is no part that two variants have")
    text = json.dumps(dict(sorted(confirmed.items())), indent=2, ensure_ascii=False) + "\n"
    (root / CONFIRMED).write_text(text, encoding="utf-8")


def _fitting(
    part: str, before: dict[str, Any], sums: dict[str, str], differing: list[str], why: str
) -> dict[str, Any]:
    """The entry of a part as it is now; without a reason only when every variant changed."""
    same = sorted(name for name in sums if before.get(name) == sums[name])
    if same and not why:
        raise ValueError(f"{part}: {', '.join(same)} did not change; say why with --why")
    if (new := _new_apart(before, differing)) and not why:
        raise ValueError(f"{part}: {', '.join(new)} differ now; say why with --why")
    entry = sums | {WHY: why or "changed in every variant"}
    return entry | {APART: differing} if differing else entry


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Checks the parts or confirms one."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="name every part that no longer fits together")
    commands.add_parser("count", help="how many files each variant has for itself, for a release")
    one = commands.add_parser("confirm", help="the variants of a part fit together as they are")
    one.add_argument("part", nargs="?", default="")
    one.add_argument("--every", action="store_true", help="every part `check` names, as it is")
    one.add_argument("--why", default="", help="why the other variants need no change")
    args = parser.parse_args(argv)
    if args.command == "confirm":
        try:
            confirm(root, open_parts(root) if args.every else [args.part], args.why)
        except ValueError as error:
            sys.stderr.write(f"{error}\n")
            return 2
        return 0
    if args.command == "count":
        counted = [f"{name.capitalize()} {len(own)}" for name, own in own_files(root).items()]
        sys.stdout.write(f"Files of its own: {', '.join(counted)}\n")
        return 0
    problems = register_problems(root) + shared_problems(root) + parity_problems(root)
    sys.stderr.write("".join(f"{problem}\n" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
