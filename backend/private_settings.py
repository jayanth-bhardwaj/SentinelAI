"""Load an operator-provisioned secret without copying it into the environment."""

import os
import stat
from pathlib import Path


def required(name):
    value = secret(name)
    if not value:
        raise RuntimeError("Configure " + name + " or its private file.")
    return value


def secret(name, default=None):
    path = os.getenv(name + "_FILE")
    if not path:
        return os.getenv(name, default)
    if not Path(path).is_absolute():
        raise RuntimeError("Use an absolute path for " + name + "_FILE")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o077
                or info.st_uid not in (0, os.geteuid())
            ):
                raise ValueError
            data = stream.read(65537)
            if len(data) > 65536 or not data.strip():
                raise ValueError
            return data.decode("utf-8").rstrip("\r\n")
    except (OSError, ValueError):
        raise RuntimeError(
            "Cannot load private "
            + name
            + "_FILE. Check ownership, permissions and content."
        ) from None
