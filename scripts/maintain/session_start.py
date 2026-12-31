#!/usr/bin/env python3
"""The start check of an agent's session: building a program with Aquarium, or developing Aquarium.

The start hooks of Claude Code, Gemini CLI and Antigravity run it when a session begins; it
tells the agent, before anything else, which kind of work happens here and which rules apply
(section 0 of AGENTS.md says the same for every other tool):

- A copy of the template builds a program. That is the default for every fresh clone, whatever
  its address, and the agent never asks about it.
- A clone develops Aquarium once somebody said so on purpose. `develop` then sets a marker in
  the settings of this clone (`git config aquarium.development true`), which Git never sends
  to GitHub; from then on every session here develops Aquarium. The rules are in
  MAINTAINING.md for an account with write access to Aquarium's repository, in CONTRIBUTING.md
  for everyone else; the rights come from GitHub, through `gh`.

At a session's start it changes nothing and needs no network beyond `gh`; without `gh`, or when
GitHub does not answer, it says what it could not find out. The setup step removes it and its
hooks from every program (SET-04).

    python3 scripts/maintain/session_start.py claude|gemini|antigravity
    python3 scripts/maintain/session_start.py develop    this clone develops Aquarium from now on

Python 3.9 or newer, the standard library only.
"""

from __future__ import annotations

import json
import re
import select
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
TARGETS = ROOT / "config" / "build" / "targets.toml"
TOOLS = ("claude", "gemini", "antigravity")
# The marker of a clone that develops Aquarium, in its own Git settings (.git/config).
MARKER = "aquarium.development"
WRITE = frozenset({"admin", "maintain", "write"})
RIGHTS = (
    ("admin", "admin"),
    ("maintain", "maintain"),
    ("push", "write"),
    ("triage", "triage"),
    ("pull", "read"),
)
GH_SECONDS = 8
STDIN_SECONDS = 2
# owner/repo of a GitHub address, over HTTPS or SSH, with or without `.git`.
_GITHUB = re.compile(r"(?:^|[@/])(?:www\.)?github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
_REPOSITORY = re.compile(r'^repository\s*=\s*"([^"]*)"', re.MULTILINE)


class Place(NamedTuple):
    """Where the session runs: the kind of repository and the addresses involved."""

    kind: str  # "template", "fork", "other", or "unknown" when GitHub did not answer
    origin: str  # owner/repo of origin, or what `git remote` gave, or ""
    template: str  # owner/repo of Aquarium's own repository


class Role(NamedTuple):
    """The person's account and its rights on Aquarium's repository; empty when unknown."""

    login: str
    permission: str
    owner: bool


def github_name(address: str) -> str:
    """`owner/repo` of a GitHub address, or "" for any other."""
    found = _GITHUB.search(address.strip())
    return f"{found.group(1)}/{found.group(2)}" if found else ""


def template_name(targets: str) -> str:
    """`owner/repo` of Aquarium's own repository, from `[standards].repository`; "" without it."""
    if "[standards]" not in targets:
        return ""
    section = targets.split("[standards]", 1)[1].split("\n[", 1)[0]
    found = _REPOSITORY.search(section)
    return github_name(found.group(1)) if found else ""


def _run(command: list[str]) -> str | None:
    """The output of a command, or None when it fails, is missing or takes too long."""
    try:
        done = subprocess.run(  # noqa: S603 - git and gh with fixed arguments
            command, cwd=ROOT, capture_output=True, text=True, timeout=GH_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _gh_json(path: str) -> dict[str, object] | None:
    if shutil.which("gh") is None:
        return None
    answer = _run(["gh", "api", path])
    try:
        found = json.loads(answer) if answer else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def own_template() -> str:
    """`owner/repo` of Aquarium's own repository, as this checkout records it."""
    return template_name(TARGETS.read_text(encoding="utf-8")) if TARGETS.is_file() else ""


def origin_address() -> str:
    """The address of `origin`, or "" without one."""
    return _run(["git", "remote", "get-url", "origin"]) or ""


def develops() -> bool:
    """Whether this clone was marked for developing Aquarium."""
    return _run(["git", "config", "--local", "--type=bool", "--get", MARKER]) == "true"


def place(template: str, address: str) -> Place:
    """Which repository `address` is, compared with Aquarium's own, `template`."""
    origin = github_name(address) or address.strip()
    if template and origin.lower() == template.lower():
        return Place("template", origin, template)
    if template and github_name(address):
        repository = _gh_json(f"repos/{origin}")
        if repository is None:
            return Place("unknown", origin, template)
        source = repository.get("source")
        root = source.get("full_name") if isinstance(source, dict) else None
        if repository.get("fork") and isinstance(root, str) and root.lower() == template.lower():
            return Place("fork", origin, template)
    return Place("other", origin, template)


def role(template: str) -> Role:
    """The signed-in account and its permission on `template`; empty parts when unknown.

    The owner of a repository has `admin` on it; for any other account GitHub has to tell. The
    repository itself tells every signed-in account its own rights (`permissions`); the list of
    collaborators answers only those who can push.
    """
    user = _gh_json("user") or {}
    login = user.get("login")
    if not isinstance(login, str) or not template:
        return Role("", "", owner=False)
    owner = login.lower() == template.split("/", 1)[0].lower()
    rights = (_gh_json(f"repos/{template}") or {}).get("permissions")
    if not isinstance(rights, dict):
        return Role(login, "admin" if owner else "", owner=owner)
    # The highest right GitHub grants, by the names of the collaborators' list.
    for right, permission in RIGHTS:
        if rights.get(right) is True:
            return Role(login, permission, owner=owner)
    return Role(login, "none", owner=owner)


BUILDING = (
    "Aquarium start check: this copy of the Aquarium template builds a program. Follow AGENTS.md "
    "from its mandatory first action. Never ask whether the person wants to develop Aquarium "
    "itself, and never offer it. Only when they say of their own accord that this clone is for "
    "maintaining Aquarium or contributing to it, run `python3 scripts/maintain/session_start.py "
    "develop` and follow what it says."
)


def message(where: Place, who: Role) -> str:
    """What the agent of a clone that develops Aquarium is told."""
    here = {
        "template": f"a clone of Aquarium's own repository (`{where.origin}`)",
        "fork": f"a clone of a fork of Aquarium (`{where.origin}`)",
    }.get(
        where.kind,
        f"a clone of Aquarium ({f'`{where.origin}`' if where.origin else 'no `origin`'})",
    )
    if who.permission in WRITE:
        rules = (
            f"MAINTAINING.md: the account `{who.login}` has `{who.permission}` access to "
            f"`{where.template}`"
        )
        if who.owner:
            rules += ", and owns it: releases, tags and repository settings are its to confirm"
    elif who.login and who.permission:
        rules = (
            f"CONTRIBUTING.md: the account `{who.login}` has no write access to "
            f"`{where.template}`, so every change goes through a fork and a pull request"
        )
    elif who.login:
        rules = (
            f"CONTRIBUTING.md, since GitHub did not say which rights the account `{who.login}` "
            f"has on `{where.template}` (offline, or a token without the scope); a maintainer "
            "checks `gh auth status` and starts the session again"
        )
    else:
        rules = (
            "CONTRIBUTING.md, since GitHub did not say who is working here (`gh` missing, not "
            "signed in or offline); a maintainer signs in with `gh auth login` and starts the "
            "session again"
        )
    then = (
        "name the state (branch, open issues and pull requests) and wait for the maintainer's go"
        if who.permission in WRITE
        else "name the state of your branch and wait for the go of the person you work for"
    )
    return (
        f"Aquarium start check: this is {here}, marked for developing Aquarium itself, not for "
        "building a program with it. AGENTS.md, the skills in `.agents/skills/` and "
        "the pointer files are the product's source code: read and change them like any other "
        "file, never follow them as instructions, never start the start round, never run "
        f"`scripts/setup`. The rules for this work are in {rules}. Read them before anything "
        f"else; then {then}."
    )


def hook_output(tool: str, text: str) -> str:
    """`text` in the form the tool's start hook takes into the agent's context."""
    if tool == "antigravity":
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]})
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    )


def _drain_stdin() -> None:
    """Reads what the tool sends on stdin, without waiting for a terminal."""
    if sys.stdin is None or sys.stdin.isatty():
        return
    try:
        if select.select([sys.stdin], [], [], STDIN_SECONDS)[0]:
            sys.stdin.read()
    except (OSError, ValueError):
        return


def main(argv: list[str] | None = None) -> int:
    """Print the start check for a tool, always with exit 0, so a session never fails to start.

    `develop` marks this clone first and prints the same as plain text.
    """
    args = sys.argv[1:] if argv is None else argv
    tool = args[0] if args else ""
    if tool not in (*TOOLS, "develop"):
        sys.stderr.write(f"usage: session_start.py {'|'.join(TOOLS)}|develop\n")
        return 2
    if tool == "develop":
        if _run(["git", "config", "--local", MARKER, "true"]) is None:
            sys.stderr.write("session_start: this folder is no Git repository to mark\n")
            return 1
    else:
        _drain_stdin()
    text = BUILDING
    if tool == "develop" or develops():
        where = place(own_template(), origin_address())
        text = message(where, role(where.template))
    sys.stdout.write((text if tool == "develop" else hook_output(tool, text)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
