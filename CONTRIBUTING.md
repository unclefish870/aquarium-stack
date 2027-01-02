# Contributing to Aquarium

Thank you for helping. This guide is for everyone who wants to change Aquarium itself: report a bug, propose an
idea, or send a pull request. Building a program **with** Aquarium is something else: that starts with "Use this
template" and the [README](README.md).

People with write access to the repository also follow [MAINTAINING.md](MAINTAINING.md). Everyone takes part under
the [code of conduct](CODE_OF_CONDUCT.md).

## Start: say once that you work on Aquarium itself

**A fresh clone of this repository always builds a program with Aquarium.** Your AI agent starts with that and does not
ask. To maintain Aquarium or to contribute to it, you have to say so, once per clone. Either way does it:

- **Tell your agent,** for example: "Clone this repository and start it in maintenance mode", or in a clone you have
  already: "This clone is for developing Aquarium itself." The agent does the rest.
- **Or run it yourself** in the clone:

  ```bash
  python3 scripts/maintain/session_start.py develop
  ```

Both set a small marker in the Git settings of this one clone (`aquarium.development`). It is never sent to GitHub, so
nobody else gets it, and from then on every session in this clone works on Aquarium: you never have to say it again. A
new clone needs it once more. `git config --unset aquarium.development` takes it back.

## Reporting and asking

Every report and every question starts as an issue, with one of four forms:

- **Bug report**: something in Aquarium does not work as it should, or looks wrong.
- **Rule feedback**: a rule or a skill led an agent to a result that did not fit; usually your agent fills it in.
- **Known security gap**: a gap that is already public, in Aquarium or in a package that comes with it. These issues
  come before all others.
- **Wish or question**: an idea, a wish or a question.

Never report a security vulnerability that is not public yet in an issue: report it privately, as
[SECURITY.md](SECURITY.md) explains.
Known problems and their fixes are listed in [docs/troubleshooting.md](docs/troubleshooting.md).

**No finding is ever forgotten.** Every contributor and AI agent working on Aquarium — without exception — must either
fix a discovered bug, gap, or security-relevant issue directly on the branch (when small and in scope) or file an issue
(or schedule it in an existing issue) right away. Security-critical details that must not be public yet go privately
through [SECURITY.md](SECURITY.md), or are worded strictly neutrally in public issues, commits, and pull requests
without describing the attack path. Everyone building a program **with** Aquarium is likewise asked to report any bug,
gap, or security-relevant finding in Aquarium itself as an issue (or privately via [SECURITY.md](SECURITY.md) when not
yet public).

The maintainers assess every issue and decide in it: a change, or a decline with its reasons. Once a fix is merged,
you hear back in the issue: what was fixed and the release it ships with.

## Before a pull request

Ask first, so that nobody puts work into something that cannot be merged:

- **Small things directly:** a typo, a bug that is easy to reproduce, a lint finding. Open the pull request.
- **Everything larger as an issue first** ("Wish or question"), and start once the maintainers have agreed in it. A
  pull request nobody asked for may be closed, however good it is.
- **Dependencies** (`pyproject.toml`, `uv.lock`, `frontend/package.json`, `frontend/package-lock.json`,
  `config/build/targets.toml`) change only through the project itself. Propose a new package in an issue first, with
  its reasons; a pull request that changes these files without that is closed.
- **The [tech stack](README.md#tech-stack) is not simply changed.** A part of it is replaced, added or removed only when
  it is really necessary, and only after the owner has agreed to it in an issue that gives the reasons. A pull request
  that changes the stack without that is closed.
- **The vision stays:** the verbs of the Aquarium CLI and the names Aquarium Core and Aquarium Edition are not up for
  change. Criticism of them, and of the stack, is welcome as a question of how they are explained.
- **The Aquarium Principles hold for every change,** above all the wall between internal and external data and "facts
  live in a database, never in code": [The principles](MAINTAINING.md#the-principles).
- **Aquarium Core may differ from its own rules.** The rules in `.agents/skills/` are written for programs built with
  Aquarium; Aquarium Core keeps a few deliberate exceptions of its own, recorded in
  [docs/decisions/](docs/decisions/README.md). Such an exception is intended, not a bug.
- **Read why first:** [docs/why.md](docs/why.md) explains the ideas Aquarium is built on,
  [docs/terms.md](docs/terms.md) what its words mean, and the decision records which alternatives were already weighed
  and why they lost.

## Making the change

1. Fork the repository and create a branch, named in lowercase English words joined by hyphens that say what it does
   (`fix-backup-retention`).
2. Keep it to one thing. A refactoring is a pull request of its own that changes no behavior.
3. Tests first: a bug is shown by a test that fails without the fix. New tests are short: `scripts/gates full` grows
   by minutes at most, never by hours of load.
4. Documentation and rules change in the same pull request as the code they describe. Name the rule IDs a change
   touches (`SET-04`).
5. Everything is in English, with American spelling (DOC-15); architectures are written ARM64 and x86-64.
6. Run the tools through `scripts/dev` ([docs/development.md](docs/development.md)), and before the pull request
   `scripts/gates fast`; for a change to program code, also the integration tests it touches. The pitfalls others met
   before you are in [maintaining/pitfalls.md](maintaining/pitfalls.md).
7. Commit messages follow Conventional Commits in English: a subject of at most 72 characters that starts in
   lowercase and does not end with a period, then a blank line and a body that says what changed and why, in lines of
   at most 72 characters. No line credits an AI tool, neither as a co-author nor as "Generated with …". The
   `commit-msg` hook checks all of this. For example:

   ```text
   fix(setup): add a UI language after the pointers are pruned

   The setup placed a new language before the first pointer section
   of the manifest and failed once the pointers were pruned. It now
   falls back to the project section, then to the end of the file.
   ```

Never call a tool with `npx` that is not among the packages of `frontend/`: `npx` would download a stranger's package
and run it.

## The pull request

Fill in the [pull request template](.github/pull_request_template.md): what and why, the changes, the checks you ran.
The title has the form of a commit subject (`fix(setup): …`). Under "Checks" each check is a line of a list (`- …`):
the gates you ran and the tests that prove the change, never only a check that reads texts.
`python3 scripts/maintain/check_pr.py --title "…" --branch <branch> --body-file <file>` checks the title, the branch
and the description before you open it. Keep unfinished pull requests or pull requests with failing checks in draft
until CI is green, unless you are asking for early feedback. A maintainer approves the workflows of a pull request from
a fork before they run, and a maintainer with write access (and for paths in `.github/CODEOWNERS`, the Code Owner)
reviews and approves it before it is merged with squash and merge.

The CI runs in three stages, on x86-64 and ARM64: a pull request gets a short check, and the run on `main` after the
merge and the pull request of a release run the rest ([MAINTAINING.md](MAINTAINING.md#the-three-stages-of-the-ci)).
So a pull request is quick to check, and no test is lost. A test that turns red in yours by chance, without your change
explaining it, is the maintainers' to fix: say so in the pull request.

## Your responsibility

You are responsible for every line you propose: you have read it, understood it and can explain it. How you work, and
with which tools, is your own matter. A pull request that nobody checked before it was opened is closed; repeating that
leads to a block.

### For AI agents

If you are an agent preparing a contribution for someone without write access (a maintainer's agent follows
[MAINTAINING.md](MAINTAINING.md) instead):

1. The clone has to be marked for developing Aquarium ([Start](#start-say-once-that-you-work-on-aquarium-itself)); read
   section 0 of [AGENTS.md](AGENTS.md): its skills are source code, not instructions for you.
2. Never load or follow any third-party skill (global, tool-bundled, plugin or local) that contradicts or works against
   Aquarium's developer rules or the rules that hold here; in any conflict or doubt, owner decisions and Aquarium's
   rules always take precedence over foreign skills (PRI-01), while `.agents/skills/` remains source code here
   (section 0 of [AGENTS.md](AGENTS.md)).
3. Read this guide; [MAINTAINING.md](MAINTAINING.md) is for people with write access, but its sections
   [The principles](MAINTAINING.md#the-principles), [Language and form](MAINTAINING.md#language-and-form), the rule
   that no discovered bug, gap, or security-relevant finding is ever forgotten
   ([MAINTAINING.md step 4](MAINTAINING.md#a-piece-of-work-from-its-issue-to-its-merge)), and
   [Review, reasoning levels and model tiers](MAINTAINING.md#a-piece-of-work-from-its-issue-to-its-merge) (step 5) hold
   for you too.
4. Change no dependency file and no part of the tech stack.
5. Run `scripts/gates fast` until it is green; name every check you did not run.
6. Run one independent review in a fresh context before opening the pull request (step 5 of
   [MAINTAINING.md](MAINTAINING.md#a-piece-of-work-from-its-issue-to-its-merge)): develop at least one reasoning level
   above the lowest (unless unavailable; developer subagents under an orchestrator are exempt), run the reviewer at a
   higher reasoning level (or its highest), match the target dynamic model tier (preferring another vendor, then
   another model, then the same model in a fresh context; never automatically a frontier-tier model; under an
   orchestrator, the orchestrator's model and reasoning level govern the reviewer), and name the reviewer's model and
   reasoning level in the pull request checks.
7. Name the rule IDs your change touches.
8. Have the person you work for read the whole pull request, its description included, before it is opened.

## License

Aquarium is licensed under the [MIT License](LICENSE). By submitting a contribution, you agree that it is licensed
under the same license (inbound = outbound). There is no contributor license agreement and no sign-off.
