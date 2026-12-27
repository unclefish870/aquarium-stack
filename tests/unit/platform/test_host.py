"""What the program needs of the host: a kernel with pidfd, room in /dev/shm (CTR-15, DAT-11)."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.kernel.errors import ConfigError
from app.platform import host
from app.platform.variant import SHM_NEEDED

MIB = 1024 * 1024


@pytest.mark.parametrize(
    ("release", "found"),
    [
        ("6.8.0-45-generic", (6, 8)),
        ("6.18.33.2-microsoft-standard-WSL2", (6, 18)),
        ("5.3", (5, 3)),
        ("4.19.0-27-amd64", (4, 19)),
        ("6", (6, 0)),
        ("unknown", (0, 0)),
    ],
)
def test_the_kernel_s_version_comes_from_its_release(release: str, found: tuple[int, int]) -> None:
    assert host.kernel(release) == found


def test_a_kernel_older_than_5_3_is_refused() -> None:
    host.check_kernel("5.3.0-1-generic")
    host.check_kernel("6.1.0")
    with pytest.raises(ConfigError) as refused:
        host.check_kernel("5.2.21")
    assert refused.value.message_key == "kernel_too_old"
    assert refused.value.params == {"found": "5.2.21", "needed": "5.3"}
    host.check_kernel()  # the kernel of these tests


def _statvfs(size: int, free: int) -> object:
    return SimpleNamespace(f_frsize=4096, f_blocks=size // 4096, f_bavail=free // 4096)


def test_dev_shm_must_hold_the_shared_files_of_the_databases_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "aquarium"
    folder.mkdir()
    monkeypatch.setattr(os, "statvfs", lambda _: _statvfs(2 * SHM_NEEDED, SHM_NEEDED))
    host.check_shared_memory(tmp_path, folder)
    monkeypatch.setattr(os, "statvfs", lambda _: _statvfs(2 * SHM_NEEDED, SHM_NEEDED - 4096))
    with pytest.raises(ConfigError) as refused:
        host.check_shared_memory(tmp_path, folder)
    assert refused.value.message_key == "shm_too_small"
    assert refused.value.params == {
        "folder": str(tmp_path),
        "size": f"{2 * SHM_NEEDED / MIB:.0f} MiB",
        "free": f"{(SHM_NEEDED - 4096) / MIB:.0f} MiB",
        "needed": f"{SHM_NEEDED / MIB:.0f} MiB",
    }


def test_what_the_container_s_files_take_counts_as_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restart of a process with the sidecars of its databases in use is not refused."""
    folder = tmp_path / "aquarium"
    folder.mkdir()
    (folder / "db-1-shared").write_bytes(b"x" * (MIB // 2))
    found = host.shared_memory(tmp_path, folder)
    assert found.ours >= MIB // 2
    needed = SHM_NEEDED
    monkeypatch.setattr(os, "statvfs", lambda _: _statvfs(needed, needed - found.ours))
    host.check_shared_memory(tmp_path, folder)


def test_an_unmeasurable_dev_shm_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as refused:
        host.check_shared_memory(tmp_path / "missing", tmp_path)
    assert refused.value.message_key == "shm_unusable"
