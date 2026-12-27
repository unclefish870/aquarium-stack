"""The indexes over the program's documents (DAT-07)."""

from app.platform.document_index import Index, index_key


def test_the_index_keeps_truth_values_apart_from_numbers() -> None:
    assert index_key(True) == (1, True)
    assert index_key(1) == (2, 1)
    assert index_key(1.5) == (2, 1.5)
    assert index_key([1]) is None
    index = Index[dict[str, object]]([], "x")
    assert index.equal({"not": "indexed"}) == []
