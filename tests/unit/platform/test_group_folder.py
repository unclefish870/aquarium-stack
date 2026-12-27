"""The folder the processes share in memory (CTR-13)."""

import os
from pathlib import Path

import pytest

from app.kernel.errors import ConfigError
from app.platform import group_folder


def test_a_folder_of_another_user_and_group_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "shared"
    group_folder.require(folder)
    info = folder.stat()
    monkeypatch.setattr(os, "geteuid", lambda: info.st_uid + 1)
    monkeypatch.setattr(os, "getegid", lambda: info.st_gid + 1)
    monkeypatch.setattr(os, "getgroups", lambda: [info.st_gid + 1])
    with pytest.raises(ConfigError) as refused:
        group_folder.require(folder)
    assert refused.value.message_key == "database_folder_foreign"
    monkeypatch.setattr(os, "getgroups", lambda: [info.st_gid])
    group_folder.require(folder)  # another user ID of the group
