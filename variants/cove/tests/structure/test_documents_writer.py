"""Only one module writes the program's documents, and only by setting or deleting (DAT-07).

What writes a file is `DocumentFiles` in platform/document_writer.py, in every process; the wiring
hands it over. A change sets or deletes a document under its ID (platform/document_record.py), so
that a change made again does no harm. The store itself, `dbm.sqlite3` with its connection, is
known only in platform/documents.py, so that no other code writes past the queue of a file, or
opens a file without the locks a restore waits for (BAK-04).
"""

import ast

from blocks import in_app, sources

# The code that writes the documents, and those that may build it.
WRITER = "app.platform.document_writer.DocumentFiles"
WRITER_USERS = {"platform/document_writer.py", "bootstrap.py"}
STORE_USERS = {"platform/document_writer.py", "platform/documents.py"}


def _modules() -> dict[str, ast.Module]:
    return {in_app(path): ast.parse(path.read_text(encoding="utf-8")) for path in sources()}


def _imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names |= {module} | {f"{module}.{alias.name}" for alias in node.names}
    return names


def test_only_the_wiring_uses_the_code_that_writes() -> None:
    found = [
        name
        for name, tree in _modules().items()
        if WRITER in _imports(tree) and name not in WRITER_USERS
    ]
    assert found == []


def test_only_the_writer_opens_a_store() -> None:
    store = {"app.platform.documents.Store", "app.platform.documents.write_new"}
    found = [
        name
        for name, tree in _modules().items()
        if _imports(tree) & store and name not in STORE_USERS
    ]
    assert found == []


def test_only_one_module_knows_the_store_of_python_and_its_connection() -> None:
    knows = [
        name
        for name, tree in _modules().items()
        if any(module.split(".")[0] == "dbm" for module in _imports(tree))
        or any(isinstance(node, ast.Attribute) and node.attr == "_cx" for node in ast.walk(tree))
    ]
    assert knows == ["platform/documents.py"]
