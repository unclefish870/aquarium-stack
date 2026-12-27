"""The fixed values of the variant that another product decides (platform/variant.py)."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from app.platform import database_engine, host, variant


def test_the_index_multiwriter_maps_has_the_size_the_check_counts(tmp_path: Path) -> None:
    """Another version of multiwriter may size its files otherwise: then `SHM_NEEDED` changes."""
    database_engine.load()
    path = tmp_path / "probe.sqlite"
    name = database_engine.uri(path, created=False)
    with closing(sqlite3.connect(name, uri=True)) as connection:
        connection.execute("CREATE TABLE t (x)")
        connection.commit()
        index = database_engine.sidecar(path, "mwidx").stat()
        lock = database_engine.sidecar(path, "mwlock").stat()
        assert (index.st_size, lock.st_size) == (variant.INDEX_BYTES, variant.LOCK_BYTES)
        assert index.st_blocks * 512 < variant.INDEX_BYTES // 10  # sparse: it fills as it is used
    size = os.statvfs(host.SHM)
    assert size.f_blocks * size.f_frsize >= variant.SHM_NEEDED
