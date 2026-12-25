"""What travels with the mouse when a sound or a part is dragged. The same on every page."""
from __future__ import annotations

from PySide6.QtCore import QMimeData

from qs7.library import Library, Sound

SOUND, PART = "application/x-qs7-sound", "application/x-qs7-part"


def carry_sound(sound: Sound) -> QMimeData:
    mime = QMimeData()
    mime.setData(SOUND, f"{sound.bank},{sound.number}".encode())
    return mime


def carry_part(part: int) -> QMimeData:
    mime = QMimeData()
    mime.setData(PART, str(part).encode())
    return mime


def _numbers(mime: QMimeData, kind: str, count: int) -> list[int] | None:
    try:
        found = [int(n) for n in bytes(mime.data(kind).data()).decode().split(",")] if mime.hasFormat(kind) else []
    except ValueError:
        return None
    return found if len(found) == count else None


def carried_sound(mime: QMimeData, library: Library) -> Sound | None:
    found = _numbers(mime, SOUND, 2)
    return library.get(*found) if found else None


def carried_part(mime: QMimeData) -> int | None:
    found = _numbers(mime, PART, 1)
    return found[0] if found and 0 <= found[0] < 16 else None
