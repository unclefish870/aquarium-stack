#!/usr/bin/env python3
"""Runs commands in the program of one variant, laid out as a project has it (docs/development.md).

The template in its own folder is Reef: its tests, mypy and the linters read `src/` together with
`variants/reef/`. Every other variant is checked in a copy outside the repository, which
`scripts/prune.py` settles on it as the setup step does, so never two variants at once:

    scripts/dev python3 scripts/maintain/in_variant.py cove -- pytest -q tests/unit/platform
    scripts/dev python3 scripts/maintain/in_variant.py cove -- mypy -- lint-imports --no-cache

Each command after a `--` runs at the same time as the others, in the same copy; the exit code is
the first that is not 0. The copy lies in the temporary folder and goes after the last command. It
holds the files as they are, uncommitted changes included, and its generated documents are written
anew.

On the host it runs what needs Docker, such as the image gates; the copy uses the dev image and the
toolchain of the template, and its image is called after the variant:

    python3 scripts/maintain/in_variant.py cove -- scripts/gates check --part image-run

`--here` settles the folder this lies in and runs nothing: for the CI, whose checkout goes
afterward, and for the copy on the host. With it and with `--locked`, the lock files, the notices
and the chat package follow the variant too, as after the setup step; that needs the network.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
import prune  # noqa: E402 - scripts/ is on the path only now

ROOT = Path(__file__).resolve().parents[2]
_NODE_MODULES = "frontend/node_modules"
_BUILT = "src/app/entrypoints/web/static/build/vue"
# Beside them the folder holds only what a build loads, and the packages `uv.lock` names by path.
_TOOLCHAIN = ("toolchain/.dockerignore", "toolchain/README.md")
_WHEELS = "toolchain/wheels"


def commands_of(arguments: Sequence[str]) -> list[list[str]]:
    """The commands of a command line, each after a `--` of its own."""
    commands: list[list[str]] = []
    for argument in arguments:
        if argument == "--":
            commands.append([])
        elif commands:
            commands[-1].append(argument)
        else:
            raise ValueError(f"{argument!r} stands before the first --")
    if not commands or not all(commands):
        raise ValueError("name a command after each --")
    return commands


def environment(root: Path) -> dict[str, str]:
    """The environment of a command in the copy: its own sources, and its own Git index."""
    outside = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    path = f"{root / 'src'}:{root / 'scripts'}"
    return {**outside, "PYTHONPATH": path, "MYPYPATH": str(root / "src")}


def on_host() -> bool:
    """Whether this runs outside the dev container."""
    return os.environ.get("AQUARIUM_DEV_CONTAINER") != "1"


def host_environment(variant: str) -> dict[str, str]:
    """The environment of a command on the host: images of its own name, the dev image as it is."""
    outside = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    project = f"aquarium-{variant}"
    return {**outside, "COMPOSE_PROJECT_NAME": project, "AQUARIUM_DEV_NO_BUILD": "1"}


def prepare_on_host(root: Path, template: Path, variant: str) -> None:
    """Gives the copy the template's toolchain and dev image, and settles it as the CI does.

    The dev container settles it, since only it has the formatters `scripts/prune.py` calls.

    `scripts/update_toolchain fetch` only ever adds to the toolchain, so the copy may share it. Only
    the packages the lock files name by their path are there twice, as the dev container needs them.
    """
    toolchain = root / "toolchain"
    shutil.copytree(template / _WHEELS, root / _WHEELS)
    for entry in (template / "toolchain").iterdir():
        if f"toolchain/{entry.name}" in _TOOLCHAIN:
            shutil.copy2(entry, toolchain / entry.name)
        elif entry.name != "wheels":
            (toolchain / entry.name).symlink_to(entry)

    def dev_image(folder: Path, environ: dict[str, str]) -> str:
        command = ["docker", "compose", "-f", "compose.dev.yaml", "config", "--images", "dev"]
        found = subprocess.run(  # noqa: S603 - fixed
            command, cwd=folder, env=environ, check=True, capture_output=True, text=True
        )
        return found.stdout.strip()

    images = dev_image(template, dict(os.environ)), dev_image(root, host_environment(variant))
    subprocess.run(["docker", "tag", *images], check=True)  # noqa: S603, S607 - the dev image
    here = "scripts/maintain/in_variant.py"
    for command in (
        ["git", "init", "-q"],
        ["scripts/dev", "python3", here, variant, "--here"],
        ["git", "add", "--all"],
    ):
        subprocess.run(command, cwd=root, env=host_environment(variant), check=True)  # noqa: S603


def follow(root: Path) -> None:
    """Writes anew what follows from the packages and texts a variant has, as the setup step does.

    The lock files keep every version: only what the variant lacks leaves them.
    """
    npm = ["npm", "install", "--package-lock-only", "--ignore-scripts", "--loglevel", "error"]
    packages = [sys.executable, "scripts/vue.py", "install"]
    (root / _NODE_MODULES).unlink(missing_ok=True)  # the link to the template's, which stay
    for command, folder in (
        (["uv", "lock", "--quiet"], root),
        (npm, root / "frontend"),
        (packages, root),
        ([sys.executable, "scripts/licenses.py", "generate"], root),
        ([sys.executable, "scripts/generate_docs.py"], root),
        ([sys.executable, "scripts/chat_package.py"], root),
    ):
        subprocess.run(command, cwd=folder, env=environment(root), check=True)  # noqa: S603 - fixed


def settle_here(root: Path, variant: str) -> None:
    """Settles the folder itself on the variant, for a copy or a checkout that goes afterward.

    Raises:
        ValueError: Something in it is not committed: settling removes files for good.
    """
    git = ["git", "-c", f"safe.directory={root}", "-C", str(root)]
    head = [*git, "rev-parse", "--quiet", "--verify", "HEAD"]
    if subprocess.run(head, check=False, capture_output=True).returncode == 0:  # noqa: S603 - fixed; a copy has no commit
        status = [*git, "status", "--porcelain"]
        if subprocess.run(status, check=True, capture_output=True).stdout:  # noqa: S603 - fixed
            raise ValueError("the folder holds changes that are not committed")
    prune.choose_variant(root, variant)
    follow(root)


def prepare(root: Path, template: Path) -> None:
    """Gives the copy what Git ignores and its commands need, and its generated documents."""
    (root / _BUILT).mkdir(parents=True, exist_ok=True)  # the interface, which it does not build
    if (template / _NODE_MODULES).is_dir():
        (root / _NODE_MODULES).symlink_to(template / _NODE_MODULES)
    for file in _TOOLCHAIN:
        (root / file).parent.mkdir(exist_ok=True)
        shutil.copy2(template / file, root / file)
    if (template / _WHEELS).is_dir():
        shutil.copytree(template / _WHEELS, root / _WHEELS)
    for command in (["git", "init", "-q"], [sys.executable, "scripts/generate_docs.py"]):
        subprocess.run(command, cwd=root, env=environment(root), check=True)  # noqa: S603 - fixed


def run(root: Path, commands: Sequence[Sequence[str]], environ: dict[str, str]) -> int:
    """Runs the commands at the same time; prints each one's output whole, in their order."""

    def one(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        program = shutil.which(command[0]) or command[0]
        return subprocess.run(  # noqa: S603 - the caller's command, a list without shell
            [program, *command[1:]],
            cwd=root,
            env=environ,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )

    failed = 0
    with ThreadPoolExecutor(len(commands)) as pool:
        for command, done in zip(commands, pool.map(one, commands), strict=True):
            sys.stdout.write(f"== {' '.join(command)}: {done.returncode}\n{done.stdout}")
            sys.stdout.flush()
            failed = failed or done.returncode
    return failed


def main(argv: Sequence[str] | None = None, template: Path = ROOT) -> int:
    """Settles the copy and runs the commands in it."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("variant", choices=prune.variant_names(prune.load_manifest(template)))
    parser.add_argument("--here", action="store_true", help="settle this folder, run nothing")
    parser.add_argument("--locked", action="store_true", help="the lock files follow too")
    given = list(sys.argv[1:] if argv is None else argv)
    border = given.index("--") if "--" in given else len(given)
    options = parser.parse_args(given[:border])
    variant = options.variant
    if options.here:
        try:
            settle_here(template, variant)
        except ValueError as error:
            parser.error(str(error))
        return 0
    try:
        commands = commands_of(given[border:])
    except ValueError as error:
        parser.error(str(error))
    if on_host():
        with tempfile.TemporaryDirectory(prefix="aquarium-variant-") as temp:
            root = prune.copy_files(template, Path(temp) / "template")
            prepare_on_host(root, template, variant)
            return run(root, commands, host_environment(variant))
    with prune.as_variant(template, variant) as root:
        prepare(root, template)
        if options.locked:
            follow(root)
        return run(root, commands, environment(root))


if __name__ == "__main__":
    raise SystemExit(main())
