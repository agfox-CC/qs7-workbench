"""Writing files so that a failure part way never costs the version that was there."""
from __future__ import annotations

import os
import pathlib
import shutil
import stat


def replace_text(path, text: str) -> None:
    """Write a whole text file. The previous version stays beside it as .bak."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh, old = path.with_name(path.name + ".new"), path.with_name(path.name + ".bak")
    try:
        with fresh.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            if old.exists():
                old.chmod(stat.S_IREAD | stat.S_IWRITE)
            shutil.copyfile(path, old)          # only what is in it: a read-only mark on the .bak would stop every later save
        os.replace(fresh, path)
    finally:
        fresh.unlink(missing_ok=True)


def write_new(path, data: bytes) -> None:
    """Write a file that must not exist yet. It gets its name only once every byte is on the disk."""
    path = pathlib.Path(path)
    part = path.with_name(path.name + ".part")
    try:
        with part.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            raise FileExistsError(f"{path} already exists")
        part.rename(path)
    finally:
        part.unlink(missing_ok=True)
