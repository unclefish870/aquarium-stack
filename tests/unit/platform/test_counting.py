"""The counts every process that answers requests shares, in Django's cache (UI-18)."""

from pathlib import Path

import pytest

from app.kernel.errors import AdapterError
from app.platform import counting
from app.platform.counting import COUNT, counted
from databases import core_database


@pytest.fixture(autouse=True)
def _django(tmp_path: Path) -> None:
    core_database(tmp_path / "core.sqlite", tmp_path / "locks")


def test_each_call_counts_one_more_and_a_new_count_starts_from_the_saved_one() -> None:
    key = f"{COUNT}calls:anna"
    asked: list[int] = []

    def saved() -> int:
        asked.append(1)
        return 40

    assert [counted(key, 60, saved) for _ in range(3)] == [41, 42, 43]
    assert asked == [1]  # only for a count the cache does not hold yet
    assert counted(f"{COUNT}calls:ben", 60) == 1


def test_a_count_needs_a_key_of_the_counts() -> None:
    with pytest.raises(ValueError, match="count:"):
        counted("calls:anna", 60)


def test_a_count_that_is_gone_every_time_is_an_error_and_never_a_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def gone(key: str, *_args: object, **_kwargs: object) -> int:
        raise ValueError(f"Key '{key}' not found.")

    monkeypatch.setattr(counting.cache(), "incr", gone)
    with pytest.raises(AdapterError) as failed:
        counted(f"{COUNT}calls:anna", 60)
    assert failed.value.message_key == "count_failed"


def test_many_sessions_never_take_the_place_of_a_count() -> None:
    """The counts have room of their own, or their cache keeps them apart from the rest."""
    from django.core.cache import caches  # noqa: PLC0415 - Django is set up

    key = f"{COUNT}calls:anna"
    assert counted(key, 60) == 1
    for number in range(100):
        caches["default"].set(f"session:{number}", "x" * 100_000, 60)
    assert counted(key, 60) == 2
