"""Set lists, in the same file format as the browser version, so files move between the two."""
from __future__ import annotations

import dataclasses
import json
import pathlib

from . import codec as c
from .files import replace_text


@dataclasses.dataclass
class Song:
    title: str = "Song"
    kind: str = "prog"      # "prog" or "mix"
    bank: int = 0
    number: int = 0
    key: int = 0            # half steps


def _whole(value, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return max(low, min(high, 0))


def load(path) -> list[Song]:
    try:
        items = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise ValueError
    except ValueError:
        raise ValueError(f"{pathlib.Path(path).name} is not a set list from this controller.") from None
    songs = []
    for i in items:
        kind = "mix" if i.get("k") == "mix" else "prog"
        title = i.get("t")
        songs.append(Song(str("Song" if title is None else title)[:80], kind, _whole(i.get("b"), 0, 4),
                          _whole(i.get("n"), 0, c.COUNT[kind] - 1), _whole(i.get("s"), -12, 12)))
    return songs


def save(path, songs: list[Song]) -> None:
    """Write the list, keeping the previous version beside it as .bak."""
    items = [{"t": s.title, "k": s.kind, "b": s.bank, "n": s.number, "s": s.key} for s in songs]
    replace_text(path, json.dumps(items, indent=1, ensure_ascii=False))
