from __future__ import annotations

import os
import stat
from pathlib import Path


def write_new_secret(path: Path) -> None:
    """Create a 32-byte secret with mode 0600. umask-safe via fchmod."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    fd = os.open(str(path), flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, os.urandom(32))
    finally:
        os.close(fd)


def read_secret(path: Path) -> bytes:
    """Read the secret as raw bytes (no strip). Refuse if group/other bits are set."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"secret file not found: {path}")
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise PermissionError(
            f"secret file {path} must not be group/world accessible (mode {oct(mode)})"
        )
    return path.read_bytes()
