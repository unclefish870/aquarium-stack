"""The JSON of the program's documents (FMT-03, DAT-07)."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.platform.document_format import DocumentsError, decode, encode

# The format holds integers of 64 bits; JSON's others are refused before they are written.
json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(min_value=-(2**63), max_value=2**64 - 1)
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=5), children, max_size=3)
    ),
    max_leaves=10,
)


def test_the_format_is_json_indented_by_two_with_sorted_keys() -> None:
    content = encode({"tools": {"1": {"name": "exiftool", "make": "Ä"}}})
    assert content == (
        b'{\n  "tools": {\n    "1": {\n      "make": "\xc3\x84",\n      "name": "exiftool"\n'
        b"    }\n  }\n}\n"
    )


@given(st.dictionaries(st.text(min_size=1, max_size=5), json_values, max_size=4))
def test_any_json_document_round_trips(document: dict[str, object]) -> None:
    tables = {"t": {"1": document}}
    assert decode(encode(tables), Path("d.json")) == tables


@pytest.mark.parametrize("value", [2**64, {1: "a key that is no text"}])
def test_a_value_json_cannot_hold_is_refused(value: object) -> None:
    with pytest.raises(DocumentsError) as raised:
        encode({"t": {"1": {"v": value}}})
    assert raised.value.message_key == "documents_not_json"


@pytest.mark.parametrize(
    "content",
    [b"{", b"[1, 2]", b"\xff", b'{"t": [1]}', b'{"t": {"x": {}}}', b'{"t": {"1": 2}}'],
)
def test_text_that_is_not_of_this_form_is_damaged(content: bytes) -> None:
    with pytest.raises(DocumentsError) as raised:
        decode(content, Path("d.json"))
    assert raised.value.message_key == "documents_damaged"
    assert decode(b"\n", Path("d.json")) == {}
