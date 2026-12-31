"""scripts/maintain/mirror_images copies the images of the build by digest (SET-08, REL-04).

The script runs in a copy with a Docker that only records its calls.
"""

import os
import subprocess
import tomllib
from pathlib import Path

import pytest

from conftest import ROOT

SCRIPT = Path("scripts/maintain/mirror_images")
BASE = "sha256:" + "a" * 64
UV = "sha256:" + "b" * 64
TARGETS = f"""[base_image]
name = "debian"
release = "13-slim"
mirror = "ghcr.io/owner/template/debian"
index_digest = "{BASE}"

[uv]
image = "ghcr.io/astral-sh/uv"
version = "0.13.9"
mirror = "ghcr.io/owner/template/uv"
index_digest = "{UV}"
"""
# Records every call; `imagetools inspect` answers with the digest of the image it copied.
DOCKER = """#!/bin/sh
echo "docker $*" >>"$CALLS"
case "$*" in
  *"imagetools inspect"*debian*) echo "$BASE_DIGEST" ;;
  *"imagetools inspect"*uv*) echo "$UV_DIGEST" ;;
esac
"""


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """A copy of the script and a targets.toml without the images of a block."""
    root = tmp_path / "copy"
    (root / SCRIPT).parent.mkdir(parents=True)
    (root / "config" / "build").mkdir(parents=True)
    text = (ROOT / SCRIPT).read_text(encoding="utf-8")
    # Split, so that scripts/prune does not take the strings for markers of this file.
    marker = "  # aquarium" + ":{} block external-db\n"
    start, end = marker.format("begin"), marker.format("end")
    text = text[: text.index(start)] + text[text.index(end) + len(end) :]
    (root / SCRIPT).write_text(text, encoding="utf-8")
    (root / SCRIPT).chmod(0o755)
    (root / "config" / "build" / "targets.toml").write_text(TARGETS, encoding="utf-8")
    return root


def _run(root: Path, *args: str, **env: str) -> tuple[subprocess.CompletedProcess[str], str]:
    tools = root.parent / "bin"
    tools.mkdir(exist_ok=True)
    (tools / "docker").write_text(DOCKER, encoding="utf-8")
    (tools / "docker").chmod(0o755)
    calls = root.parent / "calls.log"
    base = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MIRROR_"))}
    base |= {"PATH": f"{tools}:{base['PATH']}", "CALLS": str(calls)}
    base |= {"BASE_DIGEST": BASE, "UV_DIGEST": UV, **env}
    done = subprocess.run(  # noqa: S603 - the copied script, a list without shell
        [str(root / SCRIPT), *args],
        cwd=root,
        env=base,
        capture_output=True,
        text=True,
        check=False,
    )
    return done, calls.read_text(encoding="utf-8") if calls.exists() else ""


def test_without_confirm_it_only_shows_the_copies(copy: Path) -> None:
    done, calls = _run(copy)
    assert done.returncode == 0, done.stderr
    copied = f"would copy debian:13-slim@{BASE} to ghcr.io/owner/template/debian:13-slim"
    assert copied in done.stderr
    assert "needs the owner's permission" in done.stderr
    assert calls == ""
    assert _run(copy, "--save")[0].returncode == 2


def test_each_image_is_copied_by_its_digest_and_checked(copy: Path) -> None:
    done, calls = _run(copy, "--confirm", MIRROR_PREFIX="localhost:5000/test")
    assert done.returncode == 0, done.stderr
    created = "imagetools create --tag localhost:5000/test/"
    assert f"{created}debian:13-slim debian:13-slim@{BASE}" in calls
    assert f"{created}uv:0.13.9 ghcr.io/astral-sh/uv:0.13.9@{UV}" in calls
    other, _ = _run(copy, "--confirm", MIRROR_PREFIX="localhost:5000/test", UV_DIGEST=BASE)
    assert other.returncode == 1
    assert f"has digest {BASE} instead of {UV}" in other.stderr


def test_the_dockerfile_starts_from_the_official_images_by_digest() -> None:
    """SET-08: the copies are the safe source, never where the build starts from."""
    targets = tomllib.loads((ROOT / "config/build/targets.toml").read_text(encoding="utf-8"))
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    base, uv = targets["base_image"], targets["uv"]
    assert f"ARG BASE_IMAGE={base['name']}:{base['release']}@{base['index_digest']}\n" in dockerfile
    assert f"ARG UV_IMAGE={uv['image']}:{uv['version']}@{uv['index_digest']}\n" in dockerfile
