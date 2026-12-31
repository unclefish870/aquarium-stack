# Local toolchain cache

The build installs Python packages, npm packages, Debian packages, Python and the tools straight from their sources,
pinned by `uv.lock`, `frontend/package-lock.json` and `config/build/targets.toml`. This folder holds only the rest:
files without a dependable source, such as the Playwright browser of the dev stage, and the source packages that go
with every release (REL-01, REL-03, REL-04).

`scripts/update_toolchain fetch` fills it and checks every file; `scripts/dev` runs it before every build. The files that
come with Aquarium are loaded from the release of Aquarium the project is built with, and a project keeps no copy of
them (SET-07). Files the project adds or changes itself come from its own release (REL-03). Git ignores everything here
except this file and `.dockerignore`; only a project without GitHub adds its own files with `git add --force`. The build
reads the folder as the named build context `toolchain` and verifies every SHA-256 again; `.dockerignore` keeps the
source packages (`sources/`) and the base image status (`.base-image/`) out of it, because the build never reads them
there.
