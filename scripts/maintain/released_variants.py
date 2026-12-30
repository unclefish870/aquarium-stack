#!/usr/bin/env python3
"""The lock on a released variant: whatever changed since its last release names an issue.

A variant people build with changes only for a reason somebody can read. This check lays out each
variant twice as the setup step leaves it in a project, from the last release tag and from the
files as they are, and compares every file. `variants/changes.toml` names the issue of each
difference; one without an issue, and an entry without a difference, is a problem. A variant the
last release did not hold is new and stays free until it is released.

    scripts/dev python3 scripts/maintain/released_variants.py check
    scripts/dev python3 scripts/maintain/released_variants.py list

`check_push.py ready` runs `check` before every push; `list` shows the changes by issue, for the
pull request and the notes of a release.
"""

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import product
from pathlib import Path
from typing import Any

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import prune  # noqa: E402 - scripts/ is on the path only now

ROOT = Path(__file__).resolve().parents[2]
REGISTER = Path("variants/changes.toml")
# Written from other files, which are compared themselves.
WRITTEN = ("chat/**", "**/SHA256SUMS", ".agents/skills/aquarium-main/references/index.md")
# Each tree is laid out by its own rules, in a process of its own.
_LAY_OUT = """
import sys
from pathlib import Path
sys.path.insert(0, "scripts")
import prune
prune.choose_variant(Path("."), sys.argv[1])
only = prune.Selection(template_only=True)
prune.prune_repository(Path("."), only, relock=False, regenerate_docs=False)
"""


def _git(root: Path, *arguments: str) -> bytes:
    return subprocess.run(  # noqa: S603 - Git with the arguments of this file
        ["git", *arguments],  # noqa: S607 - git from PATH
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout


def last_release(root: Path) -> str:
    """The newest release tag this branch holds, no candidate."""
    held = ("tag", "--merged", "HEAD", "--sort=-version:refname", "--list", "v*")
    tags = [tag for tag in _git(root, *held).decode().split() if "-" not in tag]
    if not tags:
        raise ValueError("no release tag is here; fetch them with `git fetch --tags origin`")
    return tags[0]


def _laid_out(tree: Path, variant: str) -> dict[str, bytes]:
    """The files of a project of the variant."""
    subprocess.run(  # noqa: S603 - this Python with the text above
        [sys.executable, "-B", "-c", _LAY_OUT, variant], cwd=tree, check=True, capture_output=True
    )
    return {
        name: (tree / name).read_bytes()
        for name in prune.repo_files(tree)
        if not prune.matches_any(name, WRITTEN)
    }


def _version(files: dict[str, bytes]) -> bytes:
    """The version of Aquarium the files are."""
    targets = tomllib.loads(files[prune.TARGETS_PATH.as_posix()].decode())
    return str(targets["standards"]["version"]).encode()


def differing(old: dict[str, bytes], new: dict[str, bytes]) -> list[str]:
    """The files that differ in more than the version, which every release changes.

    Both versions are left out on both sides: a text may name the last release in either.
    """
    versions = (_version(old), _version(new))

    def plain(content: bytes | None) -> bytes | None:
        for version in versions:
            content = content and content.replace(version, b"0.0.0")
        return content

    return sorted(
        name for name in old.keys() | new.keys() if plain(old.get(name)) != plain(new.get(name))
    )


def changed_files(root: Path, tag: str, variant: str) -> list[str]:
    """The files that differ in a project of the variant since the release `tag`."""
    with tempfile.TemporaryDirectory(prefix="aquarium-released-") as temp:
        before, now = Path(temp) / "before", Path(temp) / "now"
        with tarfile.open(fileobj=BytesIO(_git(root, "archive", tag))) as archive:
            archive.extractall(before, filter="data")
        prune.copy_files(root, now)
        return differing(_laid_out(before, variant), _laid_out(now, variant))


def released(root: Path, tag: str) -> list[str]:
    """The variants the release held."""
    manifest = tomllib.loads(_git(root, "show", f"{tag}:{prune.MANIFEST_PATH}").decode())
    now = prune.variant_names(prune.load_manifest(root))
    return [name for name in now if name in manifest.get("variant", {})]


def compare(root: Path) -> tuple[dict[int, list[str]], list[str]]:
    """The changes by issue, and what the register lacks or has too much."""
    if shutil.which("ruff") is None:  # without it, blank lines stay where marked ones went
        raise ValueError("ruff is not here; run this in the dev container, with scripts/dev")
    entries: list[dict[str, Any]]
    entries = tomllib.loads((root / REGISTER).read_text("utf-8")).get("change", [])
    tag = last_release(root)
    variants = released(root, tag)
    with ThreadPoolExecutor() as pool:
        changed = dict(
            zip(
                variants, pool.map(lambda one: changed_files(root, tag, one), variants), strict=True
            )
        )
    named: dict[int, list[str]] = {}
    open_files = {variant: set(files) for variant, files in changed.items()}
    problems = []
    named_there = [
        (int(entry["issue"]), variant, glob)
        for entry in entries
        for variant, glob in product(entry["variants"], entry["files"])
    ]
    for issue, variant, glob in named_there:
        found = [file for file in changed.get(variant, []) if prune.matches_any(file, [glob])]
        if not found:
            problems.append(
                f"{REGISTER}: {glob} of #{issue} did not change in {variant} since {tag}; "
                "take it out"
            )
        named.setdefault(issue, []).extend(f"{variant}: {file}" for file in found)
        open_files.get(variant, set()).difference_update(found)
    problems += [
        f"{variant}: {file} changed since {tag} without an issue in {REGISTER}"
        for variant, files in open_files.items()
        for file in sorted(files)
    ]
    return named, problems


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Checks the register or shows the changes by issue."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("command", choices=("check", "list"))
    args = parser.parse_args(argv)
    try:
        named, problems = compare(root)
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.stderr.write(f"{error}\n")
        return 2
    if args.command == "list":
        for issue, files in sorted(named.items()):
            sys.stdout.write(f"#{issue}\n" + "".join(f"  {f}\n" for f in dict.fromkeys(files)))
    sys.stderr.write("".join(f"{problem}\n" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
