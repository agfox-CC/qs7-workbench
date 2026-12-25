"""The sample project, House sketch, made from real sounds."""
from __future__ import annotations

from conftest import ROOT
from qs7 import codec as c
from qs7.library import Library
from qs7.project import Project

E0, B2, C3, G6 = 28, 59, 60, 103
PARTS = (   # bank, number, volume, pan, effect send, octave, lowest key, highest key, played by the QS7's keys
    (3, 123, 96, 3, 20, 2, 0, 127, False),
    (0, 43, 88, 3, 5, 2, E0, B2, True),
    (3, 2, 80, 3, 35, 2, 0, G6, True),
    (0, 57, 74, 2, 60, 2, C3, G6, True),
    (1, 111, 70, 4, 40, 2, 0, 127, False),
    (3, 23, 58, 1, 30, 2, 0, 127, False),
    (1, 67, 66, 5, 45, 2, 0, 127, False),
    (2, 94, 48, 3, 75, 3, 0, 127, False),
)


def library() -> Library:
    """All 640 sounds. The User bank is always December 24's, so a newer backup changes no test."""
    kept = c.split_syx((ROOT / "backups/QS7-backup-2026-12-24.syx").read_bytes())
    lib = Library.load(ROOT)
    lib.use_user_bank([c.data_of(m) for m in kept if m[5] == c.USER_PROGRAM], "the backup of December 24, 2026")
    return lib


def sample() -> Project:
    """Eight parts as last saved, then three changes that are not saved yet."""
    lib = library()
    build = Project.empty("House sketch")
    for part, (bank, number, volume, pan, send, octave, low, high, keys) in enumerate(PARTS):
        build.add(part, lib.get(bank, number), low, high, keys)
        for key, raw in (("Volume", volume), ("Pan", pan), ("Effect Level", send)):
            build.set(part, f"Level/{key}", raw)
        build.set(part, "Pitch/Octave", octave)
    project = Project(build.now)
    project.set(1, "Filter/Frequency", 24, layer=1)
    project.set_range(2, C3, G6)
    project.set(3, "Level/Volume", 62)
    return project
