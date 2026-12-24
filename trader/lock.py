"""Bitta nusxa ishlashi uchun fayl qulfi (Linux va Windows)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import IO

if sys.platform == "win32":
    import msvcrt

    def _take(f: IO) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

    def _drop(f: IO) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _take(f: IO) -> None:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _drop(f: IO) -> None:
        fcntl.flock(f, fcntl.LOCK_UN)


def acquire(path: Path | str) -> IO | None:
    """Qulfni oladi. Boshqa jarayon ushlab tursa None. Qulf fayl yopilganda yoki jarayon o'lganda bo'shaydi."""
    f = open(path, "a+")
    try:
        _take(f)
    except OSError:
        f.close()
        return None
    return f


def release(f: IO) -> None:
    try:
        _drop(f)
    finally:
        f.close()


def is_held(path: Path | str) -> bool:
    f = acquire(path)
    if f is None:
        return True
    release(f)
    return False
