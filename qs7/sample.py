"""The sample project House sketch, for whoever opens the program the first time: a drum kit, a bass under the left hand, piano and
strings over it, and four sounds more. Made from the preset sounds in the Library, because the program comes without them."""
from __future__ import annotations

from pathlib import Path

from .library import Library
from .project import Project

TITLE = "House sketch"
E0, B2, C3, G6 = 28, 59, 60, 103
PARTS = (   # bank, number, volume, pan, effect send, octave, lowest key, highest key, played by the QS7's keys
    (3, 123, 96, 3, 20, 2, 0, 127, False),
    (3, 48, 88, 3, 5, 2, E0, B2, True),
    (3, 2, 80, 3, 35, 2, C3, G6, True),
    (3, 57, 62, 2, 60, 2, C3, G6, True),
    (1, 111, 70, 4, 40, 2, 0, 127, False),
    (3, 23, 58, 1, 30, 2, 0, 127, False),
    (1, 67, 66, 5, 45, 2, 0, 127, False),
    (2, 94, 48, 3, 75, 3, 0, 127, False),
)


def make(library: Library) -> Project:
    project = Project.empty(TITLE)
    for part, (bank, number, volume, pan, send, octave, low, high, keys) in enumerate(PARTS):
        project.add(part, library.get(bank, number), low, high, keys)
        for key, raw in (("Level/Volume", volume), ("Level/Pan", pan), ("Level/Effect Level", send), ("Pitch/Octave", octave)):
            project.set(part, key, raw)
    return Project(project.now)


def write(path: Path, library: Library) -> bool:
    """Only if there is none. False: there is, and it stays as it is."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    make(library).save(path)
    return True
