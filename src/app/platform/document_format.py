"""The JSON of the program's documents: in a backup, and wherever a file of them is text (FMT-03).

A file holds tables by name, a table its documents by their numeric ID. The text is indented by 2,
its keys sorted, UTF-8 with a last newline. Every variant writes the documents of a backup in this
form, whatever it stores them in, so that a backup never depends on the store (BAK-02).
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from app.kernel.errors import AdapterError, ConfigError
from app.platform.files import decode_json, encode_json

# The name of a group of documents, which is the name of its file.
GROUP = re.compile(r"[a-z][a-z0-9_]{0,63}")

# Any (QUA-02): documents are schemaless by definition (DAT-07).
type Tables = dict[str, dict[str, dict[str, Any]]]


class DocumentsError(AdapterError):
    """A document file is damaged or cannot be read or written, or a change is no JSON."""


def check_variant(folder: Path, suffix: str) -> None:
    """Refuses the /config of another variant, whose documents this one would not see.

    Each variant names the file of a group after its store. The first start writes documents, so
    a folder that has some, and none of this variant, is another's.

    Args:
        folder: The documents' folder, `AppPaths.documents`.
        suffix: What this variant's files end in (`documents.SUFFIX`).

    Raises:
        ConfigError: `config_other_variant`.
    """
    if not folder.is_dir():
        return
    groups = [file for file in sorted(folder.iterdir()) if _is_group(file)]
    if groups and all(file.suffix != suffix for file in groups):
        raise ConfigError("config_other_variant", folder=str(folder.parent), file=groups[0].name)


def _is_group(file: Path) -> bool:
    """Whether this is a group's file, not one a store keeps beside it or writes for a moment."""
    return file.suffix[1:].isalnum() and GROUP.fullmatch(file.stem) is not None


def encode(tables: Mapping[str, Any]) -> bytes:
    """The JSON of the tables: indented by 2, sorted keys, UTF-8, a last newline.

    Raises:
        DocumentsError: `documents_not_json`, a value JSON cannot hold, such as a key that is no
            text or an integer beyond 64 bits.
    """
    try:
        return encode_json(tables, indented=True) + b"\n"
    except TypeError as error:
        raise DocumentsError("documents_not_json", detail=str(error)) from error


def decode(content: bytes, path: Path) -> Tables:
    """The tables of a file's content; an empty file holds none.

    Raises:
        DocumentsError: `documents_damaged`, no JSON or not of this form.
    """
    if not content.strip():
        return {}
    try:
        tables = decode_json(content)
    except json.JSONDecodeError as error:
        raise DocumentsError("documents_damaged", file=str(path)) from error
    if not _of_the_form(tables):
        raise DocumentsError("documents_damaged", file=str(path))
    return cast("Tables", tables)


def _of_the_form(tables: object) -> bool:
    """Tables by name, documents by their numeric ID, each document an object."""
    if not isinstance(tables, dict):
        return False
    return all(
        isinstance(table, dict)
        and all(
            isinstance(k, str) and k.isdigit() and isinstance(d, dict) for k, d in table.items()
        )
        for table in tables.values()
    )
