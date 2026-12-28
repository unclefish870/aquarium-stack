"""What each variant has for itself, and that a change to one reaches the others."""

import json
from pathlib import Path

import pytest

from blocks import ROOT, copied
from maintain import variant_parts

# reads the texts of the repository, or starts a program that may (QUA-14)
pytestmark = pytest.mark.texts

_BLOCKS = """
[core]
files = ["src/shared.py", "config/build/**"]

[template_only]
files = ["variants/*"]

[variant.lagoon]
files = ["variants/lagoon/**"]
names = ["lagoon"]

[variant.reef]
files = ["variants/reef/**"]
names = ["reef"]
"""
_PARTS = """
[[part]]
name = "store"
reason = "another product"
lagoon = ["src/store.py"]
reef = ["src/store.py", "src/more.py"]

[[part]]
name = "alone"
reason = "only Reef has it"
lagoon = []
reef = ["src/alone.py"]
"""
_MARK = "# aquarium" + ":"  # apart, so that no test takes it for a marker of this file
_SHARED = f"""same = 1
theirs = 2  {_MARK}variant lagoon
{_MARK}begin variant reef
ours = 3
{_MARK}end variant reef
"""


def _write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


@pytest.fixture
def family(tmp_path: Path) -> Path:
    """Two variants with one part in both, one part in Reef alone and a shared file with both."""
    _write(tmp_path, "config/build/blocks.toml", _BLOCKS)
    _write(tmp_path, "variants/parts.toml", _PARTS)
    _write(tmp_path, "variants/confirmed.json", "{}\n")
    _write(tmp_path, "src/shared.py", _SHARED)
    _write(tmp_path, "variants/lagoon/src/store.py", "lagoon\n")
    for name in ("store", "more", "alone"):
        _write(tmp_path, f"variants/reef/src/{name}.py", f"{name}\n")
    variant_parts.confirm(tmp_path, ["store"], "")
    variant_parts.confirm(tmp_path, ["src/shared.py"], "")
    assert variant_parts.main(["check"], tmp_path) == 0
    return tmp_path


def test_the_template_s_parts_fit_together() -> None:
    assert variant_parts.main(["check"], ROOT) == 0


@pytest.mark.parametrize(
    ("file", "text", "part"),
    [
        ("variants/reef/src/more.py", "changed\n", "store"),
        ("src/shared.py", _SHARED.replace("ours = 3", "ours = 4"), "src/shared.py"),
        ("src/shared.py", _SHARED.replace("ours = 3", "    ours = 3"), "src/shared.py"),
    ],
)
def test_a_change_in_one_variant_settles_itself(
    family: Path, capsys: pytest.CaptureFixture[str], file: str, text: str, part: str
) -> None:
    _write(family, file, text)
    assert variant_parts.main(["check"], family) == 1
    assert f"{part}: changed and not recorded yet" in capsys.readouterr().err
    assert variant_parts.main(["settle"], family) == 0
    assert variant_parts.main(["check"], family) == 0
    confirmed = json.loads((family / "variants/confirmed.json").read_text(encoding="utf-8"))
    assert confirmed[part]["why"] == "changed in reef, and no twin came apart"


def test_a_function_two_variants_had_alike_stays_alike_or_gets_a_reason(
    family: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Docstrings and comments may differ; what one variant has alone or its own way is free."""
    lagoon, reef = (f"variants/{name}/src/store.py" for name in ("lagoon", "reef"))
    alike = "class Store:\n    def get(self):\n        return 1\n"
    _write(family, lagoon, alike)
    _write(family, reef, f"# Reef's\n{alike}\n\ndef more():\n    pass\n")
    assert variant_parts.main(["settle"], family) == 0
    fixed = alike.replace("1", "2") + "\n\ndef more():\n    return 3\n"
    _write(family, lagoon, fixed)
    assert variant_parts.main(["settle"], family) == 1
    named = "store: no longer the same in every variant: src/store.py Store.get. Bring the change"
    assert named in capsys.readouterr().err
    with pytest.raises(ValueError, match=r"src/store\.py Store\.get differ now; say why"):
        variant_parts.confirm(family, ["store"], "")
    reason = ["confirm", "store", "--why", "Lagoon counts from 2"]
    assert variant_parts.main(reason, family) == 0
    assert variant_parts.main(["check"], family) == 0
    # From here on they differ on purpose, until they are alike again.
    _write(family, lagoon, fixed.replace("2", "4"))
    assert variant_parts.main(["settle"], family) == 0


def test_a_change_in_every_variant_settles_itself(family: Path) -> None:
    _write(family, "variants/reef/src/store.py", "new\n")
    _write(family, "variants/lagoon/src/store.py", "new_too\n")
    assert variant_parts.main(["check"], family) == 1
    assert variant_parts.main(["settle"], family) == 0
    assert variant_parts.read_confirmed(family)["store"]["why"] == "changed in every variant"


@pytest.mark.parametrize(("changed", "other"), [("cove", "reef"), ("reef", "cove")])
def test_a_twin_of_the_real_variants_waits_for_the_other(
    tmp_path: Path, changed: str, other: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The lock holds for the files as they are, and a gate only looks."""
    root = copied(tmp_path)
    variant_parts.main(["settle"], root)
    entry = variant_parts.read_confirmed(root)["database access"]
    twin = next(name for name in entry["alike"] if "." not in name.rpartition(" ")[2])
    place, _, function = twin.rpartition(" ")

    def change(variant: str) -> None:
        path = root / "variants" / variant / place
        text = path.read_text(encoding="utf-8") + f"\n\ndef {function}():\n    pass\n"
        path.write_text(text, encoding="utf-8")

    change(changed)
    assert variant_parts.main(["settle"], root) == 1
    assert twin in capsys.readouterr().err
    change(other)
    assert variant_parts.main(["settle"], root) == 0
    assert variant_parts.main(["check"], root) == 0


def test_a_file_every_variant_has_alike_belongs_to_what_is_shared(
    family: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(family, "variants/reef/src/store.py", "lagoon\n")
    variant_parts.confirm(family, ["store"], "Reef took Lagoon's")
    assert variant_parts.main(["check"], family) == 1
    assert "src/store.py is the same in every variant: move it" in capsys.readouterr().err
    assert variant_parts.main(["count"], family) == 0
    assert capsys.readouterr().out == "Files of its own: Lagoon 1, Reef 3\n"


def test_a_change_of_what_is_shared_or_of_one_variant_alone_is_free(family: Path) -> None:
    _write(family, "variants/reef/src/alone.py", "changed\n")
    _write(family, "src/shared.py", "new = 0\n" + _SHARED.replace("same = 1", "same = 2"))
    assert variant_parts.main(["check"], family) == 0
    with pytest.raises(ValueError, match="'alone' is no part that two variants have"):
        variant_parts.confirm(family, ["alone"], "")


def test_a_part_a_variant_lost_leaves_the_confirmed_ones(family: Path) -> None:
    _write(family, "src/shared.py", f"same = 1\ntheirs = 2  {_MARK}variant lagoon\n")
    assert variant_parts.open_parts(family) == ["src/shared.py"]
    _write(family, "src/shared.py", "same = 1\n")
    assert variant_parts.open_parts(family) == ["src/shared.py"]
    assert variant_parts.main(["settle"], family) == 0
    assert "src/shared.py" not in variant_parts.read_confirmed(family)


def test_the_register_names_every_file_and_every_variant(family: Path) -> None:
    _write(family, "variants/lagoon/src/new.py", "new\n")
    (family / "variants/reef/src/more.py").unlink()
    parts = _PARTS.replace("lagoon = []\n", "atoll = []\n").replace('"only Reef has it"', '" "')
    _write(
        family,
        "variants/parts.toml",
        parts + '\n[[part]]\nname = "again"\nreason = "x"\nlagoon = ["src/store.py"]\nreef = []\n',
    )
    assert variant_parts.register_problems(family) == [
        "variants/parts.toml: 'alone' has no reason",
        "variants/parts.toml: 'alone' names no files of lagoon",
        "variants/parts.toml: 'alone': no variant atoll",
        "variants/parts.toml: src/new.py of lagoon is in no part",
        "variants/parts.toml: src/store.py of lagoon is in two parts",
        "variants/parts.toml: reef has no file src/more.py",
    ]
