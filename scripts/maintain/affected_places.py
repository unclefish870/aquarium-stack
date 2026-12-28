#!/usr/bin/env python3
"""Every place a fix concerns, in every variant, whatever its issue says.

An issue names one place and seldom all. This search starts at the code and runs twice for a fix:

    python3 scripts/maintain/affected_places.py find WORD [WORD ...]
    python3 scripts/maintain/affected_places.py changed [--since REF]

`find` runs before the work: every place that names a function, a file or a text of an error, for
a comment in the issue. `changed` runs before a push, from the changed code, and ends with 1 while
the old code still stands somewhere else, until it changes there too or the maintainer lets it stay
(`variant_parts.py confirm`). It also names what the change may concern in another variant:

- the function of the same name in the file that variant has for itself, unchanged;
- its lines inside a changed function of a shared file, unchanged.

The pull request says of each why it stays. Below them stands who calls a changed function and
which tests and texts name it: each line wants a look. It finds code that is alike or named alike;
the same mistake in other words finds only a reader, so the pull request answers for each variant
as well.
"""

import argparse
import ast
import difflib
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import prune  # noqa: E402 - scripts/ is on the path only now
from maintain import variant_parts  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# The files with code; what a command writes from them is none.
CODE = frozenset({".py", ".ts", ".vue", ".scss", ""})
_WRITTEN = ("chat/", "docs/reference/", "frontend/src/api/generated.ts")
# Old code this long is no accident elsewhere: one line, or several in a row together.
_TELLING = 60
_NO_CODE = ("#", "//", "*", "import ", "from ")


def _git(root: Path, *arguments: str) -> str:
    done = subprocess.run(  # noqa: S603 - Git with the arguments of this file
        ["git", *arguments],  # noqa: S607 - git from PATH
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode not in {0, 1}:  # 1: `git grep` found nothing
        raise ValueError(done.stderr.strip())
    return done.stdout


def _kind(place: str) -> str:
    """Whose a place is, as the lists group it."""
    if place.startswith("variants/"):
        return place.split("/")[1]
    if place.startswith("tests/"):
        return "tests"
    return "texts" if place.endswith((".md", ".toml", ".json")) else "shared"


def places(root: Path, word: str) -> dict[str, list[str]]:
    """Every line that names the word, as `file:line`, by the variant or kind of its file."""
    found: dict[str, list[str]] = {}
    for line in _git(root, "grep", "-nIwF", "--untracked", "-e", word).splitlines():
        file, number, _ = line.split(":", 2)
        if not file.startswith(_WRITTEN):
            found.setdefault(_kind(file), []).append(f"{file}:{number}")
    return found


def report(root: Path, word: str) -> str:
    """The places of a word as a list for an issue."""
    lines = [f"`{word}`"]
    for kind, found in sorted(places(root, word).items()):
        files: dict[str, list[str]] = {}
        for place in found:
            file, _, number = place.rpartition(":")
            files.setdefault(file, []).append(number)
        named = [f"{file}:{','.join(numbers)}" for file, numbers in files.items()]
        lines.append(f"- {kind}: {', '.join(named)}")
    return "\n".join(lines) + "\n"


def changed_files(root: Path, since: str) -> dict[str, str]:
    """By file with changed code: its text before; one that is new has none."""
    base = _git(root, "merge-base", since, "HEAD").strip()
    if not base:
        raise ValueError(f"{since} has no commit in common with this branch")
    found = {}
    for line in _git(root, "diff", "--name-status", "-M", "--diff-filter=MR", base).splitlines():
        _, before, *after = line.split("\t")
        file = (after or [before])[0]
        if Path(file).suffix in CODE and not file.startswith(_WRITTEN):
            found[file] = _git(root, "show", f"{base}:{before}")
    return found


def changed_functions(before: str, after: str) -> list[str]:
    """The functions both texts have, but not alike."""
    old, new = variant_parts.functions(before), variant_parts.functions(after)
    return sorted(name for name in old.keys() & new.keys() if old[name] != new[name])


def _namesakes(root: Path, changed: dict[str, list[str]]) -> Iterator[str]:
    """The unchanged function of the same name in the file of another variant."""
    files = variant_parts.own_files(root)
    for file, names in changed.items():
        place = prune.placed(file)
        if place == file:
            continue
        for variant, own in files.items():
            if (other := own.get(place)) is None or other == file:
                continue
            here = variant_parts.functions((root / other).read_text("utf-8"))
            yield from (
                f"{other} {name}: unchanged in {variant}"
                for name in names
                if name in here and name not in changed.get(other, [])
            )


def _spans(text: str) -> dict[str, tuple[int, int]]:
    """By function name within its class: its first and last line, with the comments beside it.

    A line of another variant may stand as a comment above the function or at its end.
    """
    lines = text.splitlines()
    found = {}
    waiting: list[tuple[str, ast.stmt]] = [("", node) for node in ast.parse(text).body]
    for lead, node in waiting:
        if isinstance(node, ast.ClassDef):
            waiting += [(f"{lead}{node.name}.", inner) for inner in node.body]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            first, last = node.lineno, node.end_lineno or node.lineno
            while first > 1 and lines[first - 2].lstrip().startswith("#"):
                first -= 1
            while last < len(lines) and lines[last].lstrip().startswith("#"):
                last += 1
            found[lead + node.name] = (first, last)
    return found


def _marked_lines(
    root: Path, before: dict[str, str], changed: dict[str, list[str]]
) -> Iterator[str]:
    """The unchanged lines of single variants inside the changed functions of a shared file."""
    of = variant_parts.owners(prune.load_manifest(root))
    for file, names in changed.items():
        if prune.placed(file) != file:
            continue
        lines = (root / file).read_text("utf-8").splitlines()
        old = set(before[file].splitlines())
        for name, (first, last) in _spans("\n".join(lines)).items():
            if name not in names:
                continue
            inside = [line for line in lines[first - 1 : last] if line in old]
            for variant, marked in sorted(variant_parts.marked("\n".join(inside), of).items()):
                yield f"{file}:{first} {name}: {len(marked.splitlines())} lines of {variant}"


def old_code(before: str, after: str) -> list[list[str]]:
    """The blocks of lines a change replaced, without their indentation, if they tell anything."""
    old, new = ([line.strip() for line in text.splitlines()] for text in (before, after))
    blocks = []
    for action, start, end, *_ in difflib.SequenceMatcher(None, old, new, False).get_opcodes():
        block = [line for line in old[start:end] if line and not line.startswith(_NO_CODE)]
        if action == "replace" and sum(map(len, block)) >= _TELLING:
            blocks.append(block)
    return blocks


def _bare(text: str) -> str:
    """The lines of a text without their indentation and the empty ones, each between line ends."""
    return "\n".join(["", *(line.strip() for line in text.splitlines() if line.strip()), ""])


def _left(root: Path, before: dict[str, str]) -> Iterator[str]:
    """The old code of a change that another file still has."""
    allowed = variant_parts.read_confirmed(root)
    texts = {}
    for file in prune.repo_files(root):
        if Path(file).suffix in CODE and not file.startswith(_WRITTEN):
            texts[file] = _bare(prune.read_text(root / file) or "")
    for file, text in before.items():
        for block in old_code(text, (root / file).read_text("utf-8")):
            if variant_parts.left(block) in allowed:
                continue
            code = "\n".join(["", *block, ""])
            # In the file itself it may only have moved: then it stands there as often as before.
            moved = texts[file].count(code) >= _bare(text).count(code)
            yield from (
                f"{other} still has the old code of {file}: {variant_parts.left(block)}"
                for other, whole in texts.items()
                if code in whole and not (other == file and moved)
            )


def check(root: Path, since: str) -> tuple[list[str], list[str], list[str]]:
    """What the changes since `since` left open, what they may concern, and their functions."""
    before = changed_files(root, since)
    changed = {
        file: names
        for file, text in before.items()
        if file.endswith(".py")
        and (names := changed_functions(text, (root / file).read_text("utf-8")))
    }
    concerned = [*_namesakes(root, changed), *_marked_lines(root, before, changed)]
    functions = {name.rpartition(".")[2] for names in changed.values() for name in names}
    return [*_left(root, before)], concerned, sorted(functions)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Lists the places of words, or those the changed code concerns."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    commands = parser.add_subparsers(dest="command", required=True)
    named = commands.add_parser("find", help="every place that names one of the words")
    named.add_argument("words", nargs="+", metavar="WORD")
    since = commands.add_parser("changed", help="what the changed code of this branch concerns")
    since.add_argument("--since", default="origin/main", metavar="REF")
    args = parser.parse_args(argv)
    try:
        opened, concerned, words = (
            ([], [], args.words) if args.command == "find" else check(root, args.since)
        )
    except ValueError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    sys.stdout.write("\n".join(report(root, word) for word in words if not word.startswith("__")))
    sys.stderr.write("".join(f"concerned? {line}\n" for line in concerned))
    sys.stderr.write("".join(f"open: {line}\n" for line in opened))
    return 1 if opened else 0


if __name__ == "__main__":
    sys.exit(main())
