# Releases of Aquarium

How a version of Aquarium is prepared, checked and published. Every release needs the owner's confirmation before
its tag and before it is published ([MAINTAINING.md](../MAINTAINING.md#what-an-agent-may-do-for-a-maintainer)).

**These rules know no exception.** They hold for every release and every release candidate, always and in full, and
they stand only here: no note, plan or agreement elsewhere changes one. A rule changes only here and only with the
owner's yes to its text, and so does every new check, test or test project
([MAINTAINING.md](../MAINTAINING.md#tests-few-and-exact)). What a script can check, it refuses.

## The two kinds of releases

Aquarium has one version and one release for all its variants, and its toolchain is one archive per architecture, never
one per variant.

There are two kinds, a release and a release candidate, and nothing else: no alpha, no beta, no release for the
toolchain, no release with single files. A candidate is a complete release. Only this differs:

| | Release | Release candidate |
| --- | --- | --- |
| version, tag, title | `X.Y.Z`, `vX.Y.Z`, "Aquarium vX.Y.Z" | `X.Y.Z-rc.N`, `vX.Y.Z-rc.N`, "Aquarium vX.Y.Z-rc.N", always with the dot |
| when | the owner asks for one | an archived file changed since the last release (below), or the owner asks for one |
| CI of its pull request | the long run: `full` and the whole mutation suite | the short check, never the long run |
| package check before it | yes in a standard release (default); skipped in a fast release (patch versions only) | no, it belongs to a standard release |
| mark on GitHub | latest | pre-release, never latest; a project never takes one (REL-12); `--include-prerelease` is there for Aquarium's own test projects |

Everything else is the same for both: the branch, the changelog entry, [the page](#the-page-of-a-release), all six
attachments, the checks, the draft and [the way it goes online](#4-publishing).

**When a release candidate has to come first.** An archived file is one the build takes from Aquarium's own releases
(`from = "release"` in `config/build/targets.toml`): sqlite-multiwriter, the browser of the tests, a package Aquarium
provides itself. When one of them changed since the last release, a candidate that holds it is published before the
release. `python3 scripts/standards_release.py level` says so and names the files, and `check` refuses the release until
a candidate held them. For `publish` only a candidate that is online counts, never a tag alone.

**A published release is final.** GitHub locks it: it takes no further file, its tag stays on its commit, and the name
of the tag is used up for good, even when the release is deleted. So everything is checked while it is a draft. A
mistake found later is fixed in the next candidate or the next patch.

### Standard release and fast release

A release runs in one of two modes:

- **Standard release (default):** includes checking open issues ([1. The scope](#1-the-scope)) and running the package
  check ([2. The package check](#2-the-package-check)). Every **minor** and **major** release uses this mode, without
  exception.
- **Fast release (optional, patch versions only):** a second release option for shipping urgent fixes and security
  patches quickly, never the default. It is allowed **only for patch releases**, where only the last version number
  increases — for example, `1.6.1` to `1.6.2` uses a standard release by default and allows a fast release optionally,
  whereas `1.6.1` to `1.7.0` (minor) and `1.6.1` to `2.0.0` (major) allow only a standard release. If either
  `scripts/standards_release.py level` or the owner's version choice requires a minor or major release, fast release is
  not permitted.

In a fast release, **only the open-issue check and the package check are skipped.** Everything else stays identical to
a standard release: checking `scripts/standards_release.py level` (including whether a release candidate has to come
first), the release issue, the release branch `release-X.Y.Z`, setting versions, updating the rule set and generated
files, the changelog, [the page](#the-page-of-a-release), the test project, all six attachments, the release proof,
the full CI run with the mutation suite, the draft and [publishing](#4-publishing). If an archived file changed, the
required release candidate still comes first, as in a standard release, and neither the candidate nor the fast release
runs the open-issue check or the package check. Skipping the open-issue check applies only to reviewing and selecting
open issues for the release; it does not waive the rule that no release ships while a disabled test is still left out
of the CI ([MAINTAINING.md](../MAINTAINING.md#the-three-stages-of-the-ci)).

## Rhythm

- A security report or advisory is assessed before any other work. Its fix waits for nothing else and comes with the
  next release, with its code steps ([SECURITY.md](../SECURITY.md)): a patch (using a fast release when the owner wants
  to ship that fix immediately without the open-issue check and package check), or the level that the other changes on
  `main` ask for ([the version](#the-version)).
- Packages (Python, npm, the Debian snapshot, the tools) change only in the package check before a standard release
  ([below](#2-the-package-check)) or as a security fix. There is no package round of its own: whoever wants one starts
  a standard release.
- Projects made from the template with GitHub get their package updates weekly from Dependabot as well (5 days of
  waiting time, security fixes at once).

## The version

**No version is ever skipped.** The next version is the last release raised by one level: after 1.3.0 comes 1.3.1,
1.4.0 or 2.0.0, and nothing else. The candidates of a version count from `rc.1` without a gap. A candidate is no
release: after 1.3.0 and 1.4.0-rc.1, the next release is still one of these three.

SemVer, as for every project (REL-08). The level follows from the changes since the last release, by this table; the
highest level found wins:

| Level | When the changes hold one of these |
| --- | --- |
| **major** (`X.0.0`) | a code migration in existing projects (`### Migration` in the changelog entry), for example the move from Bootstrap 5.3 to Bootstrap 6 once Bootstrap 6, BootstrapVueNext and Tabler all carry it; a breaking change of the HTTP API; a removed or renamed command of the Aquarium CLI (its verb or its object), setting or building block; a commit marked breaking (`!` or `BREAKING CHANGE:`) |
| **minor** (`X.Y.0`) | a new building block, option, setting, command or endpoint; any `feat` commit |
| **patch** (`X.Y.Z`) | nothing of the above: fixes, rule additions and clarifications, documents and package updates, security fixes included |

`python3 scripts/standards_release.py level` reads the changes since the last release tag, proposes the level and names
every reason. It takes the breaking changes of the API from `scripts/api_exceptions.toml`: the gates let no other one
pass (`scripts/api_stability.py`), so it speaks for commits whose gates are green. A removed option raises the level
only through its commit: whoever takes one away that scripts of the users may call marks the commit breaking.

`python3 scripts/standards_release.py check --version X.Y.Z` refuses a version that skips one and a version lower than
the proposal. The owner may choose a higher level, never a lower one. When a number rises, the numbers behind it go
back to 0 (after 1.2.4, a new command makes 1.3.0).

## The page of a release

`python3 scripts/standards_release.py notes` writes the page of every release and every candidate, always in the same
form; nobody writes or changes one by hand. `check`, `notes` and `publish` refuse a page that breaks it
(`scripts/maintain/check_release_notes.py`), and `publish` writes it once more and refuses a draft whose page differs:

- **The parts,** each once and in this order: the banner, the kind, "Highlights", "What's Changed", "Issues fixed" and
  "New Contributors" (each only when there are some), the links to the full changelog and to all versions, "Updating an
  existing project", "Attachments", "Verify", "Release checks".
- **The headings** under "What's Changed", in this order, each only when it has something: Security, Migration, Code
  changes from the changelog entry; then the commits since the last release by their type: Added, Fixed, Performance,
  Changed, Documentation, Build and CI, Tests, Maintenance, Other. There is no other heading and no other name.
- **Nothing tells what Aquarium is.** The page begins with what is new; the README explains Aquarium.
- **A candidate lists everything since the last release,** never only what came since the candidate before it.
- **Every change** names `by @<account>` and its pull request `[#<n>]`. What matters about it stands in the text of the
  pull request.
- **Issues fixed,** one line below the changes: every issue the pull requests closed (`Closes #<n>` in their texts),
  when there are some. By that number the agent of a project finds that its issue is fixed and its temporary fix can go
  (REL-02). So every fix closes an issue, and an entry under Security names its number, or its advisory when it was
  reported in private: `check` refuses one without.
- **The highlights** of a patch are at most two sentences without a picture; a minor release has at most two pictures, a
  major one three.

## The CI of the template

The template runs the same `ci.yml` as a project (REL-06), for each variant in jobs of its own, whose checkout is
settled on it first ([docs/development.md](../docs/development.md#variants)). The plan job knows the template by
`.github/workflows/standards-release.yml`, which the setup step removes. What each of its three stages tests and how
long it may take is in [MAINTAINING.md](../MAINTAINING.md#the-three-stages-of-the-ci), how a project's CI differs in
[docs/development.md](../docs/development.md#the-gates). Each stage runs in parts side by side; GitHub runs 20 jobs at
once on a free account, so no stage has more than 20:

| Stage | Parts |
| --- | --- |
| pull request, also that of a candidate `release-X.Y.Z-rc.N`; test package `light` | on both architectures and in every variant the change reaches, three each: `static`, the fast gates without their tests, with Vitest; `unit-1/2` and `unit-2/2`, the unit, contract and structural tests, every second test by name (`pytest --slice K/N`) |
| push to `main`, after a merge; test package `complete`, with the stress tests (`deep`) | on both architectures the same ten jobs. Six in the folder itself, which is Reef: `image-run image-serve`; `image-gateways static audits unit-1/1`, with the audits of the packages and licenses and the history, and all of `unit`; `int-1/1 heavy-1/1`, the integration tests, the browser tests and the tests with a program of their own; `serial`, the tests that need the machine for themselves, with `pruned-1/5`, and `pruned-2/5` to `pruned-5/5` in two jobs, the program without its parts and Cove without any building block. Four in Cove, with the same parts but the audits and `pruned`. When since the last green run on `main` only Cove's own files changed, Reef runs only `static audits unit-1/1`, which holds the tests of the template; when only Reef's did, Cove runs nothing |
| push to `main` after the merge of a release branch `release-X.Y.Z` | on both architectures only `static` in the folder itself, with the build of the dev images, which the next pull requests take from the cache of `main` |
| pull request of a release branch `release-X.Y.Z` of the repository itself, and `full` started by hand; test package `complete` | `full` in both variants on both architectures (`image heavy serial` and `checks unit integration`, in Reef also `pruned` in three slices, the first of them beside `checks unit integration`), and `scripts/gates mutation --all` on x86-64 in 10 parallel shards, checked against the combined 80%; the code it mutates is the same in every variant, so it runs once |

The short run after a release takes the place of the whole one only when all of this holds, asked from Git and GitHub
(`_is_tested_release` in `scripts/workflow.py`, with the checks of `scripts/standards_release.py`): the commit is the
merged pull request of the branch `release-X.Y.Z` of this repository, it holds exactly the tree of that pull request's
head, and the CI of that head is green with a green job `Mutation scores`. When one of them does not hold or GitHub does
not answer, the whole run starts, and so it does after the merge of a candidate, whose pull request ran only the short
check.

Other pushes run nothing; the summary of such a push is named `CI status (not run)`, so it never counts as the required
`CI status`, and a push has a concurrency group of its own, so it never cancels the run of its pull request; only a
newer run of the same event replaces a canceled one. Removing the template's own parts (`scripts/prune.py
--template-only`, part of the setup step) gives a project one group for both. `standards-release.yml` creates a release
only for the squashed commit of a release branch that held the newest `main`, whose head ran its suite green and whose
run on `main` is green too.

## How a fix reaches a project

`scripts/update_standards apply` replaces only the skills, the pointer files, the template-owned blocks of `AGENTS.md`
and the chat package, never code. Every release that fixes or changes the code of Aquarium Core, a patch or a minor one
too, therefore lists the steps for existing projects under `### Code changes` in its changelog entry: per step the
files, the change and how to check it, security fixes marked and first. Each step starts with whom it concerns, `1.
[all] …` or the variants by name, `2. [Reef] …`, `3. [Cove, Atoll] …`: an update shows a project only its own. One step
has the project bring in all files with `scripts/update_standards code`, which merges the difference between two
versions with Git. The way leads only from the release directly before, and only that one is tried and guaranteed: a
project takes one version after the other and skips none (REL-12). A project from before 1.5.0 first takes
`scripts/update_standards`, `scripts/update_standards.py` and `scripts/prune.py` from the new version. What Git cannot
know gets a step of its own: files the project has to write anew, names its own code uses, settings.
`standards_release.py check` refuses a step without its brackets. A major release adds `### Migration` and becomes a
milestone of its own in a project. A project's agent notices the new version at the start of a session, proposes it
(security first) and carries out the code steps as a step of its own.

## 1. The scope

A release starts when the owner asks for one, as a **standard release** by default or as a **fast release** when the
owner explicitly chooses it for a patch version
([Standard release and fast release](#standard-release-and-fast-release)).

1. On the newest `main`, `python3 scripts/standards_release.py level` proposes the level of the release ([the
   version](#the-version)) and says whether [a candidate has to come first](#the-two-kinds-of-releases). For a fast
   release, both the proposed level and the target version must be **patch** (only the last number increases); if the
   version is minor or major, the release runs as a standard release instead.
   In a standard release, `python3 scripts/maintain/release_scope.py` also prints the pull requests merged on `main`
   since the last release tag, by their type, whether the code of Aquarium Core changed, and every open issue with its
   labels, `security` first. In a fast release, list only the commits merged on `main` since the last release tag
   (`git log --first-parent --format=%s <last-release>..origin/main`) and skip the open-issue list. The agent shows the
   output whole.
2. **Standard release only:** the agent asks which open issues are done before the release; the others stay open.
   Issues with the label `security` are always done first, and a release for them waits for no other change; one stays
   open only when the maintainer decided so in it ([packages.md](packages.md#security-fixes)). **In a fast release,
   this open-issue check is skipped.**
3. The release gets one issue of its own with the label `release`. In a standard release it lists the scope: the chosen
   issues, the issue of the package check and the release branch. In a fast release it notes the fast release mode and
   lists the pull requests merged on `main` since the last release tag and the release branch, without open-issue
   selection or a package check. The release is planned there, never in a milestone on GitHub, and the pull request of
   the release branch closes it.
4. **Standard release only:** the chosen issues are done and merged, each through its own branch and pull request;
   issues that belong together share one ([MAINTAINING.md](../MAINTAINING.md#what-an-agent-may-do-for-a-maintainer)).

## 2. The package check

Before every standard release, after the scope and the issues chosen there, comes the package check: a labeled issue, a
branch and a pull request of its own. A **fast release** skips this section and goes directly from
[1. The scope](#1-the-scope) to [3. The release branch](#3-the-release-branch). A candidate has none either: it tries
what is on `main`. The package check holds at least:

1. **What is newer.** Python (`uv tree --outdated --all-groups`, direct and transitive), npm (`npm outdated`),
   the toolchain in `config/build/targets.toml` (the Python patch release by QUA-01, Node, the tools, the browser to
   Playwright, the Debian snapshot) and the images. 5 days of waiting time, security fixes at once. Every update is
   routine or larger ([packages.md](packages.md#routine-and-larger-updates)):
   - **Routine updates** are done in this branch and tested, one step per package or group that belongs together. An
     obstacle in Aquarium's own tools (a script, a test, a setting) is fixed, not taken as a reason to wait.
   - **Every larger update** gets its own labeled issue at once, with what it needs and why. The agent lists these
     issues and asks the owner which are done before the release. Those are added to the issue of the release and
     come like its chosen issues ([the scope](#1-the-scope)), before the release branch; the others stay open.

   What stays behind is named with its reason in the pull request. **Never hold a package back quietly:** every finding
   and every package decision that is not completely clear-cut (especially any core, self-provided, or major update) is
   discussed with the maintainer immediately, and anything deferred past the release gets its own labeled issue at once
   so nothing is ever forgotten. A new base image, uv or PostgreSQL is copied into Aquarium's registry
   (`scripts/maintain/mirror_images`, with `--confirm` after the owner's confirmation): the copy is the safe source of
   every project (SET-08).
2. **Every open Dependabot alert** of the repository (Security → Dependabot): read, fix, and after the merge check
   that GitHub closed it; otherwise close it with a link to the pull request.
3. Then `scripts/update_toolchain update`, `scripts/update_toolchain check-released`, `scripts/licenses generate`,
   and before the push the short check, as on every branch, and `scripts/gates full --part checks` with the audits
   of the packages and licenses, which it does not hold. The full gates and mutation testing run in the CI of the
   release pull request.
   **New archived files (mandatory):** the CI never downloads a `from = "release"` file from its original source.
   `scripts/update_toolchain check-released` checks that it can load each of them, for all architectures: from a
   published release or candidate, or from the staged files. When it exits 1 (after a new browser of Playwright, a new
   `sqlite-multiwriter` or a new package of our own), the files are staged **before the pull request is pushed**: show
   `scripts/update_toolchain stage`, get the owner's confirmation, and run `scripts/update_toolchain stage --confirm`.
   It puts each file into Git as a commit of its own under `refs/toolchain/<SHA-256>`, where no branch and no tag leads
   and no clone loads it. Then `check-released` exits 0. Staging replaces no candidate: the release still needs one
   ([when](#the-two-kinds-of-releases)).
   **Aquarium is the safe source of every project built with it** (REL-01, SET-07): each of its releases carries the
   complete toolchain of its state, and none of them and no image copy is ever deleted. The ways of REL-03 for a
   project's own files (`own_files`, the release `toolchain`) are not for this repository; `scripts/update_toolchain`
   never makes such a release here.

How packages are updated is in [packages.md](packages.md). The package check is committed, pushed and merged, and its
merge run on `main` is green, before the release branch starts.

## 3. The release branch

The release itself is a commit `chore(release): prepare vX.Y.Z` on its own branch `release-X.Y.Z` with its own pull
request, never in the same commit or pull request as features or fixes, not even for a small patch; only a bug that its
own checks find is fixed there (below). What the release contains is on `main` before, through its own pull requests.
The pull request closes the issue of the release (`Closes #<n>`, [the scope](#1-the-scope)) and names how many files
each variant has for itself, now and at the last release (`scripts/dev python3 scripts/maintain/variant_parts.py
count`): when the numbers grow, the variants drift apart, and the pull request says why. After the release, the first
change empties `variants/changes.toml`, whose entries belong to the release before
([docs/development.md](../docs/development.md#variants)). A candidate goes the same way with its own version
(`chore(release): prepare vX.Y.Z-rc.N` on `release-X.Y.Z-rc.N`), and the issue of the release stays open. In all steps
below, `X.Y.Z` stands for its version too. A bug that the checks of the release find, above all its run on GitHub, is
fixed in the release branch and goes into the release pull request, without a branch or a run of its own; every other
one was fixed in a branch before the release branch starts. After such a fix, only the red test and what never ran are
repeated, nothing from the start.

1. **Set the version everywhere:** `[standards].version` in `config/build/targets.toml`, `[project].version` in
   `pyproject.toml` (by PEP 440 for a candidate: `1.4.0rc1`), `metadata.version` in the `SKILL.md` of every skill in
   `.agents/skills/aquarium-*/` and of its pointer in `.claude/skills/aquarium-*/`
   (`scripts/dev python scripts/maintain/pointer_skills.py`), the version markers
   `<!-- aquarium:begin <block> vX.Y.Z -->` in `AGENTS.md` and in the `SKILL.md` of `aquarium-main`, the line "Built
   with" in `AGENTS.md`, the version line in `chat/core.md`, the version label in the
   `Dockerfile` (spelled as in `pyproject.toml`) and the examples in `.github/ISSUE_TEMPLATE/`.
2. **The rule set and what is generated from it** ([rules.md](rules.md#after-every-change-to-a-skill)): the rule index,
   the checksums, the form of the rules, the chat package; then `uv.lock` (`scripts/dev uv lock`), the documents
   (`scripts/dev python scripts/generate_docs.py`) and the license notices (`scripts/licenses generate`).
3. **The changelog:** the entry for `X.Y.Z` in `CHANGELOG.md`, with `### Code changes` whenever Aquarium Core changed
   and `### Migration` for a major release. It holds everything since the last release, and an entry that closes an
   issue ends with its number, `(#<n>)`. The entry of a candidate becomes the entry of the next candidate or of the
   release: its heading gets the new version, and what came since is added.
4. **The checks before the release,** and no others. They have ended green before the branch is pushed
   ([runs on GitHub](../MAINTAINING.md#what-an-agent-may-do-for-a-maintainer)):
   - `python3 scripts/standards_release.py check --version X.Y.Z`: the versions, the rules summary, `SHA256SUMS`, the
     changelog sections, [the version](#the-version) with its level, the candidate it needs and the form of
     [the page](#the-page-of-a-release). It checks against `HEAD`; before the commit, run it in a throwaway clone with a
     trial commit of the working tree;
   - `scripts/update_toolchain check-released`: the CI can load every `from = "release"` file, for all architectures
     (exit 0);
   - the client configurations in `docs/mcp.md` against their makers' documentation (MCP-06);
   - the pictures of the README, only when a change affects them (the logo, colors, fonts, a page they show):
     `python3 scripts/maintain/readme_pictures.py all`, and every picture looked at. A mistake in a picture is fixed as
     the very first item of the next branch;
   - `scripts/gates full` on both architectures and `scripts/gates mutation --all`: the CI runs them by itself on the
     pull request of the branch `release-X.Y.Z`, in about an hour; they are not run locally before, and a candidate
     does without them. The branch holds the newest `main` when it is merged, since the tag check of
     `standards-release.yml` accepts only the tree that ran green there;
   - **one test project for a version, before its first push:** a project of the last release, with removed blocks
     (in Reef `--external-access no`), a module of its own and a changed file of Aquarium Core. Its variant changes from
     release to release: Reef in one, Cove in the next; the pull request names it. The first release with a new variant
     has no older project of it and takes one of Reef. Moving a project to a larger variant needs no test project: the
     normal tests move the real program (`tests/template/test_variants.py`). It is updated once, with the
     `scripts/update_standards apply` it has and the steps of the changelog; then one removed block is restored. The
     module and the change are still there, nothing of the update is missing, and `scripts/gates full` is green in it on
     the host (x86-64 is enough), once, after the last change of the release branch. When a step of the changelog turns
     out wrong, it is corrected and the update goes on from there. **The one of a candidate counts for its release
     too,** and what the CI on GitHub finds afterward is corrected without another one. Only a change to the program's
     own code (`src/`, `frontend/src/`, `variants/*/src/`) needs a second;
   - the attachments: `scripts/update_toolchain release vX.Y.Z` without `--confirm` bundles all six and uploads nothing;
   - **the proof:** `python3 scripts/maintain/release_proof.py X.Y.Z [PROJECT]` with the folder of the test project. It
     checks that the project is committed and was green with a whole `scripts/gates full` after the last change of the
     branch that is not only text, or that the version had its project already, checks the attachments, and runs
     `standards_release.py check` and the short check of every branch itself. Without it the
     [lock](../MAINTAINING.md#locks) lets no release branch out. A new commit on the branch needs a new proof.

## 4. Publishing

The same steps for a release and for a candidate, in this order and none left out. They begin with the owner's
confirmation, after the release pull request is merged with squash and merge
(`gh pr merge <n> --squash --delete-branch`), cleaned up with `python3 scripts/maintain/after_merge.py --pr <n>`, and
its run on `main` is green:

1. **The tag.** Set `vX.Y.Z` on the squashed commit of the release pull request on `main` and push only that single tag
   (never `--tags`, never another form of name). The workflow `standards-release.yml` checks that the commit belongs to
   the release branch, holds the exact tree that its pull request's CI ran green (for a release with `Mutation scores`)
   and that the run on `main` is green, the short one or the whole one, which it names, checks the versions and creates
   the release as a **draft** with its page.
2. **The attachments.** `scripts/update_toolchain release vX.Y.Z` shows all six; with the owner's confirmation
   `--confirm` attaches them to the draft and checks every one: the toolchain per architecture, the license sources, the
   SBOMs, the list of every file and `SHA256SUMS`.
3. **The check and the look.** On the commit of the tag, `python3 scripts/standards_release.py publish vX.Y.Z` checks
   the draft whole: version, title, mark, page, the six attachments with their checksums, every file of the toolchain,
   the CI. It changes nothing.
   Compare the page with the page of the release before, and show the owner the draft as it will stand on GitHub.
4. **Online.** Only with the owner's yes, to that draft or beforehand to the whole way of this one release:
   `python3 scripts/standards_release.py publish vX.Y.Z --confirm`. It repeats every check, puts the draft online and
   compares the result. This is the only way a release goes online, never `gh release edit` and never the web page.
5. **Afterward,** `scripts/update_toolchain stage` names the staged files the release holds now; `--confirm` removes
   them.

**A mistake in the draft** is never published and never repaired by hand on GitHub. With the owner's confirmation the
draft and its tag are deleted, the mistake is fixed in a new pull request of the same release branch, and the steps
begin again from the tag. The name of a tag is used up only once its release was online.

**Release pages are made where `gh` is signed in**, never in the dev container: a commit GitHub names no account or
pull request for stops `notes` with an error that names it.

**Never change what a tool wrote for a published text on your own**, even a sentence that looks wrong: ask the owner
before it is published. Never conclude from a decision a fact it does not state.
