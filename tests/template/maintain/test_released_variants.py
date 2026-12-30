"""The lock on a released variant: each change since its last release names an issue."""

from pathlib import Path

import pytest

import prune
from blocks import ROOT
from maintain import released_variants

# reads the texts of the repository, or starts a program that may (QUA-14)
pytestmark = pytest.mark.texts

_REGISTER = """
[[change]]
issue = 7
variants = ["reef"]
files = ["src/app/*.py", "docs/gone.md"]
"""


def test_a_change_of_a_released_variant_without_an_issue_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An entry that matches nothing is one as well, so that a release empties the register."""
    changed = {"reef": ["Dockerfile", "src/app/a.py", "src/app/b.py"]}
    monkeypatch.setattr(released_variants, "last_release", lambda _root: "v1.0.0")
    monkeypatch.setattr(released_variants, "released", lambda _root, _tag: list(changed))
    monkeypatch.setattr(released_variants, "changed_files", lambda *given: changed[given[-1]])
    (tmp_path / "variants").mkdir()
    (tmp_path / released_variants.REGISTER).write_text(_REGISTER, encoding="utf-8")

    assert released_variants.main(["list"], tmp_path) == 1
    said = capsys.readouterr()
    assert said.out == "#7\n  reef: src/app/a.py\n  reef: src/app/b.py\n"
    register = released_variants.REGISTER
    assert said.err.splitlines() == [
        f"{register}: docs/gone.md of #7 did not change in reef since v1.0.0; take it out",
        f"reef: Dockerfile changed since v1.0.0 without an issue in {register}",
    ]


def test_the_version_of_a_release_is_no_change() -> None:
    """A text may name the last release: it stays as it is when the version goes on."""

    def files(version: str, code: str) -> dict[str, bytes]:
        targets = f'[standards]\nversion = "{version}"\n'
        return {
            "config/build/targets.toml": targets.encode(),
            "src/app/a.py": b"# measured for 1.5.0",
            "src/app/b.py": code.encode(),
        }

    old = files("1.5.0", "old")
    assert released_variants.differing(old, files("1.6.0", "old")) == []
    new = {**files("1.6.0", "new"), "added.py": b""}
    assert released_variants.differing(old, new) == ["added.py", "src/app/b.py"]


def test_a_project_is_laid_out_without_what_only_the_template_has(tmp_path: Path) -> None:
    prune.copy_files(ROOT, tmp_path)
    files = released_variants._laid_out(tmp_path, "reef")
    assert "src/app/platform/documents.py" in files
    assert not [name for name in files if name.startswith(("variants/", "scripts/maintain/"))]
