"""The program with the fewest parts passes its own checks, and all offer the same API (QUA-13).

The smallest program there is: the template settled on Cove, which has none of the parts
`config/build/blocks.toml` gives to some variants alone, and without any building block. The other
copies lack single blocks of Reef; this one shows that the files of Cove need none. Cove with its
blocks runs every test of its own in the CI.

The last test compares what the variants offer: apart from the blocks only some of them have and
the state and the metrics of parts only Reef has, their HTTP API is the same.
"""

import json
from pathlib import Path
from typing import Any  # Any (QUA-02): a JSON document as json.loads reads it

import pytest

import prune
from blocks import (
    ROOT,
    as_a_program,
    check_statically,
    copied,
    passes_its_own_tests,
    passes_the_checks_of_its_interface,
    with_dependents,
)

pytestmark = [
    pytest.mark.heavy,
    pytest.mark.deep,  # the template's own matrix: only with the package complete (QUA-14)
    pytest.mark.timeout(900),
    pytest.mark.skipif(
        not (ROOT / "frontend" / "node_modules").is_dir(), reason="needs the dev container"
    ),
]
# What `status` and the metrics say of the parts `rack-cache`, `worker-limit` and `scribe`.
_ONLY_REEF = {
    *("cache_entries", "cache_rack", "cache_tmpfs", "rack_most", "shm_size", "shm_used"),
    *("cache_wait", "cache_refused"),
    *("workers_by_cores", "workers_ceiling", "workers_min", "workers_most"),
    *("scribe_queue", "scribe_failed"),
}
_GATES = "tests/unit/scripts/test_gate"
_OF_THE_TEMPLATE = (
    f"{_GATES}_parts.py::test_every_part_is_known_and_leaves_out_only_files_there_are",
    f"{_GATES}s.py::test_a_changed_helper_reaches_every_part_whose_tests_take_it",
)


def _program(tmp_path: Path, variant: str) -> Path:
    """The variant with what every variant offers and without `example`, its documents anew."""
    root = copied(tmp_path / variant)
    prune.choose_variant(root, variant)
    blocks = prune.load_manifest(root)["block"]
    offered = prune.load_manifest(ROOT)["block"]
    away = {"example", *(name for name, block in offered.items() if "variants" in block)}
    chosen = prune.Selection(blocks=frozenset(with_dependents(away) & set(blocks)))
    prune.prune_repository(root, chosen, dry_run=False, relock=False, regenerate_docs=False)
    return as_a_program(root)


def _shared(document: Any) -> Any:
    """The document without the fields and the choices of the parts only Reef has."""
    if isinstance(document, dict):
        return {key: _shared(value) for key, value in document.items() if key not in _ONLY_REEF}
    if isinstance(document, list):
        kept = (one for one in document if not isinstance(one, str) or one not in _ONLY_REEF)
        return [_shared(one) for one in kept]
    return document


def _smallest(tmp_path: Path) -> Path:
    """Cove without any building block, its generated documents anew."""
    root = copied(tmp_path / "smallest")
    prune.choose_variant(root, "cove")
    every = prune.Selection(blocks=frozenset(prune.load_manifest(root)["block"]))
    prune.prune_repository(root, every, dry_run=False, relock=False, regenerate_docs=False)
    assert not prune.load_manifest(root).get("block")
    return as_a_program(root)


def test_the_smallest_program_passes_the_static_checks(tmp_path: Path) -> None:
    check_statically(_smallest(tmp_path))


def test_the_interface_of_the_smallest_program_stays_green(tmp_path: Path) -> None:
    passes_the_checks_of_its_interface(_smallest(tmp_path))


def test_the_smallest_program_passes_its_own_tests(tmp_path: Path) -> None:
    """All but the two that hold the parts of the template's gates against its files.

    The copy still counts as the template, whose parts name tests of the blocks it lacks.
    """
    left_out = [f"--deselect={test}" for test in _OF_THE_TEMPLATE]
    passes_its_own_tests(
        _smallest(tmp_path), *left_out, "tests/unit", "tests/contract", "tests/structure"
    )


@pytest.mark.parametrize("half", [1, 2])
def test_the_smallest_program_passes_its_integration_tests(tmp_path: Path, half: int) -> None:
    passes_its_own_tests(_smallest(tmp_path), f"--slice={half}/2", "tests/integration")


def test_the_variants_offer_the_same_api(tmp_path: Path) -> None:
    """A path, a field or an answer that one of them lacks is a part, and marked as one."""
    cove, reef = (
        json.loads((_program(tmp_path, name) / "docs/openapi.json").read_text(encoding="utf-8"))
        for name in ("cove", "reef")
    )
    assert cove["paths"]
    assert _shared(cove) == cove  # nothing of these parts is left in Cove
    assert cove == _shared(reef)
