"""The name of this variant in its own /config, so that no other one starts on it (DAT-05).

Each variant keeps its data in its own way. The first start writes the name, before there is any
database; the shared check (platform/volumes.py, `check_variant`) compares it at every later one.
A /config with databases but without a name is no one of this variant: it always wrote one.
"""

import os
import secrets
from pathlib import Path

from app.kernel.errors import ConfigError
from app.platform.volumes import VARIANT_FILE


def claim(config: Path, core_db: Path, own: str) -> None:
    """Writes the name of this variant into a new /config.

    Args:
        config: The config volume.
        core_db: The core database, which the first start makes.
        own: The name (`volumes.own_variant`).

    Raises:
        ConfigError: `config_other_variant`, there is data that another variant wrote.
    """
    name = config / VARIANT_FILE
    if not own or name.exists():
        return
    if core_db.exists():
        raise ConfigError("config_other_variant", folder=str(config), own=own)
    temporary = config / f".{VARIANT_FILE}.{secrets.token_hex(4)}.tmp"
    try:
        with temporary.open("x", encoding="utf-8") as file:
            file.write(f"{own}\n")
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(name)
    finally:
        temporary.unlink(missing_ok=True)
