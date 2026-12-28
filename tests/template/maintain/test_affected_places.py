"""The search for every place a fix concerns, whatever its issue names."""

import subprocess
from pathlib import Path

import pytest

from maintain import affected_places, variant_parts

# reads the texts of the repository, or starts a program that may (QUA-14)
pytestmark = pytest.mark.texts

_MARK = "# aquarium" + ":"  # apart, so that no test takes it for a marker of this file
_BLOCKS = """
[core]
files = ["src/**", "config/build/**"]

[template_only]
files = ["variants/*"]

[part.crew]
variants = ["reef"]

[variant.cove]
files = ["variants/cove/**"]

[variant.reef]
files = ["variants/reef/**"]
"""
_PARTS = """
[[part]]
name = "store"
reason = "another product"
cove = ["src/store.py"]
reef = ["src/store.py"]
"""
_OLD = "    if value is None or value == 'nothing at all':\n        return 'the wrong answer'\n"
_MOVED = "    return 'a long line of code that only goes from one function to another'\n"
_STORE = f"def read(value):\n{_OLD}    return value\n"
_SHARED = f"""def start(value):
    value += 1
    crew(value)  {_MARK}part crew
    {_MARK}without crew alone(value)
"""


def _git(root: Path, *arguments: str) -> None:
    who = ("-c", "user.name=t", "-c", "user.email=t@localhost")
    subprocess.run(  # noqa: S603 - git with fixed arguments
        ["git", *who, *arguments],  # noqa: S607 - git from PATH
        cwd=root,
        check=True,
        capture_output=True,
    )


def _write(root: Path, texts: dict[str, str]) -> None:
    for name, text in texts.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def test_a_fix_of_one_place_names_the_others_until_each_is_settled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The twin in the other variant, its lines in a shared file, and the old code elsewhere."""
    cove, reef = (f"variants/{name}/src/store.py" for name in ("cove", "reef"))
    before = {
        "config/build/blocks.toml": _BLOCKS,
        "variants/parts.toml": _PARTS,
        "variants/confirmed.json": "{}\n",
        cove: _STORE,
        reef: f"# Reef's\n{_STORE}",
        "src/shared.py": _SHARED,
        "src/copy.py": f"def also(value):\n{_OLD}",
        "docs/data.md": "What `read` does.\n",
        "src/moved.py": f"def first(value):\n{_MOVED}\n\ndef second(value):\n    return value\n",
    }
    _write(tmp_path, before)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "before")
    fixed = _STORE.replace(_OLD, "    if not value:\n        return ''\n")
    _write(tmp_path, {cove: fixed, "src/shared.py": _SHARED.replace("+= 1", "+= 2")})
    moved = f"def first(value):\n    return value\n\n\ndef second(value):\n{_MOVED}"
    _write(tmp_path, {"src/moved.py": moved})  # still there, but no copy left behind

    assert affected_places.main(["changed", "--since", "main"], tmp_path) == 1
    said = capsys.readouterr()
    left = variant_parts.left([line.strip() for line in _OLD.splitlines()])
    assert said.err.splitlines() == [
        f"concerned? {reef} read: unchanged in reef",
        "concerned? src/shared.py:1 start: 1 lines of cove",
        "concerned? src/shared.py:1 start: 1 lines of reef",
        f"open: src/copy.py still has the old code of {cove}: {left}",
        f"open: {reef} still has the old code of {cove}: {left}",
    ]
    assert f"`read`\n- cove: {cove}:1\n- reef: {reef}:2\n- texts: docs/data.md:1" in said.out

    _write(tmp_path, {reef: fixed + "\n"})
    variant_parts.confirm(tmp_path, [left], "the copy goes with the next release")
    assert variant_parts.main(["settle"], tmp_path) == 0
    assert affected_places.main(["changed", "--since", "main"], tmp_path) == 0
    assert variant_parts.parity_problems(tmp_path) == []
    _write(tmp_path, {"src/copy.py": "\n"})
    assert variant_parts.open_parts(tmp_path) == [left]
    assert variant_parts.main(["settle"], tmp_path) == 0
    assert left not in variant_parts.read_confirmed(tmp_path)
