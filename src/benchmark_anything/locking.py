"""Use dedicated sidecars without accepting existing user-data files as locks."""

from contextlib import contextmanager
from pathlib import Path
from stat import S_ISREG

from filelock import FileLock


@contextmanager
def exclusive_sidecar(path: Path):
    # Native FileLock may truncate a regular file as part of opening a sidecar.
    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not S_ISREG(info.st_mode) or info.st_size or info.st_nlink != 1:
            raise ValueError(f"lock path is occupied: {path}")
    with FileLock(str(path), timeout=0):
        yield
