# Guide: where the build's files come from, and the files of the project itself

A project builds with what Aquarium provides and copies none of it. It needs a place of its own only for files it brings
itself: from an unreliable source, built by itself, or changed with a patch. The binding rules are SET-07 and SET-08 in
[rules-setup-milestone.md](rules-setup-milestone.md) and REL-01 to REL-05 in `aquarium-release`; whether an agent may
provide or change a package at all is STK-08 in `aquarium-packages`.

## 1. Who provides what

| Part | Comes from | The project does |
| --- | --- | --- |
| packages (PyPI, npm, Debian snapshot) and tools with a dependable source | their sources, by checksum | nothing (CTR-05) |
| files that come with Aquarium and have no dependable source (the browser, the packages Aquarium provides itself, their licenses) | the release of Aquarium named in `[standards]` | nothing (SET-07) |
| base image, uv, the database server | their official registries, by digest; Aquarium's copy as the safe source | nothing (SET-08) |
| files the project adds itself without a dependable source, and packages it built or changed | the project | one place, §2 |

## 2. One place for the project's own files

| The project | Place | Command |
| --- | --- | --- |
| publishes releases | the attachments of each release `vX.Y.Z`, only its own files in them | `scripts/update_toolchain release vX.Y.Z --confirm`; for a new file before the next release `stage --confirm` |
| on GitHub without releases, `[toolchain] own_files = "one"` | the release `toolchain`, always at the current state | `scripts/update_toolchain stage --confirm` |
| on GitHub without releases, `own_files = "versions"` | one release `toolchain-vX.Y.Z` per version of the program | the same, after every new version too |
| without GitHub | its Git | `git add --force toolchain/<folder>/<file>` |

The user chooses between `"one"` and `"versions"` when the first own file comes (REL-03). A project that starts to
publish releases changes by itself: the next release carries the files, and `stage` then removes the release
`toolchain`.

## 3. Adding a file of the project

A file from the web that has no dependable source, once per architecture:

```bash
scripts/update_toolchain add --tool <name> --arch <arch> --license <SPDX> --version <v> --from release <url>
```

A Python package the project built or changed (STK-08: the unchanged source plus one patch file in
`config/build/patches/`, built in a disposable container, version label `1.4.2+patched.1`):

```bash
scripts/update_toolchain add --kind wheel --tool <package> --arch any --reason "…" --file inbox/<wheel> <url of the original>
scripts/update_toolchain add --kind license --tool <package> --arch any --file inbox/<package>-<version>.LICENSE <url of the original>
```

The first call removes the entries of an older version of the package. Then `[tool.uv.sources]` in `pyproject.toml`
points to `toolchain/wheels/<wheel>`, `docs/build.md` gets the package's row, and `scripts/dev uv lock` follows.

Then, with the user's yes (GIT-10):

```bash
scripts/update_toolchain stage                # shows what goes where, and what goes
scripts/update_toolchain stage --confirm
scripts/update_toolchain check-released       # the CI and every other computer can load every file
```

## 4. When the project is shared

Say it before the first person outside gets the project, in plain words: their `docker build` loads your own files from
your repository. Then check:

- they can read the repository, and nobody deletes the releases with own files;
- `own_files` is `"versions"`, or the project publishes releases: with `"one"` an older state others have stops building
  as soon as a file is replaced;
- the license of every own file allows passing it on (LIC-02);
- `docs/installation.md` names the repository these files come from.

## 5. Local first: the upload at the end

Until the closing milestone the project's own files lie in the local Git. At the upload (FIN-10) `[toolchain]
repository` becomes `<owner>/<repo>`, the files leave Git (`git rm --cached`), and after the push `stage --confirm` puts
them into their release. A file above 100 MiB in the history rules out uploading the full history. A project without
own files has nothing to do.

There is no Git LFS: GitHub templates do not carry it, and releases make it unnecessary.
