"""The QS7's 640 sounds and its waveform names, to search and choose from. Nothing here talks to the QS7."""
from __future__ import annotations

import datetime
import json
import pathlib
import shutil
import re
from collections.abc import Sequence
from dataclasses import dataclass

from . import codec as c
from .files import replace_text

KINDS = ("Piano", "Chromatic", "Organ", "Guitar", "Bass", "Strings", "Brass", "Winds",
         "Synth 1", "Synth 2", "Synth 3", "Rhythm/FX", "Drums/Perc")
# GenMIDI follows the General MIDI families, eight sounds each. The other banks follow the QS7's buttons, ten each.
FAMILIES = ("Piano", "Chromatic", "Organ", "Guitar", "Bass", "Strings", "Strings", "Brass", "Winds", "Winds",
            "Synth 1", "Synth 2", "Synth 3", "Rhythm/FX", "Drums/Perc", "Rhythm/FX")
GENMIDI = 4
SIZE = c.DATA_SIZE[c.USER_PROGRAM]
WAVES = [(name, waves) for name, waves in
         json.loads((c.REFERENCE / "waveforms.json").read_text(encoding="utf-8"))["groups"].items()]


class LibraryError(Exception):
    """Something he can be told as it stands."""


def origin(bank: int, number: int) -> str:
    return f"{c.BANKS[bank] if bank < len(c.BANKS) else f'Card bank {bank}'} program {number:03d}"


@dataclass(frozen=True)
class Sound:
    bank: int
    number: int
    name: str
    kind: str
    data: bytes

    @property
    def origin(self) -> str:
        return origin(self.bank, self.number)

    @property
    def drums(self) -> bool:
        """Is any layer a drum kit?"""
        return any(c.get(self.data, start, 1) for start in c.SOUND_BITS)


def _sounds(bank: int, programs: Sequence[bytes]) -> list[Sound]:
    kind = (lambda n: FAMILIES[n // 8]) if bank == GENMIDI else (lambda n: KINDS[n // 10])
    return [Sound(bank, n, c.program_name(data), kind(n), data) for n, data in enumerate(programs)]


def saved_on(path: pathlib.Path) -> tuple[str, str]:
    """When a backup was made: a text that sorts by age, and words. From its name, because copying changes a file's date."""
    if found := re.search(r"(\d{4}-\d\d-\d\d)(?:-(\d{6}))?", path.name):
        day, clock = found[1], found[2] or ""
    else:
        day, clock = f"{datetime.datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H%M%S}".split()
    try:
        t = datetime.datetime.strptime(day + (clock or "000000"), "%Y-%m-%d%H%M%S")
    except ValueError:
        return day + clock, path.name
    return day + clock, f"{t:%B} {t.day}, {t.year}" + (f", {t.hour % 12 or 12}:{t:%M %p}" if clock else "")


def read_user_bank(path: pathlib.Path) -> list[bytes] | None:
    """The 128 User programs in a backup, or None if it does not hold them all."""
    found = {m[6]: c.data_of(m) for m in c.split_syx(path.read_bytes())
             if len(m) > 7 and m[5] == c.USER_PROGRAM and c.intact(m)}
    return [found[n] for n in range(128)] if len(found) == 128 else None


def factory_file(root) -> pathlib.Path:
    """The 512 preset sounds, read out of the QS7 this program is used with."""
    return pathlib.Path(root) / "library" / "factory-sounds.bin"


def presets(root) -> list[bytes] | None:
    """What is in that file. None: it is not there, or it is damaged."""
    path = factory_file(root)
    try:
        blob = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise LibraryError(f"{path.name} in {path.parent} cannot be opened ({e.strerror or e}). Close whatever else has it open, "
                           "and start this program again.") from None
    sounds = [blob[i:i + SIZE] for i in range(0, len(blob), SIZE)]
    return sounds if len(blob) == 512 * SIZE and all(map(any, sounds)) else None        # a power cut can leave zeros at its end


class Library:
    def __init__(self, root: pathlib.Path):
        self.sounds: list[Sound] = []
        self.user_from = ""         # where the User bank came from. Empty: there is none
        self.favorites: set[tuple[int, int]] = set()
        self._favorites_file = pathlib.Path(root) / "library" / "favorites.json"

    @classmethod
    def of(cls, root, presets: Sequence[bytes]) -> "Library":
        """With these 512 sounds as the banks 1 to 4, and no User sounds yet."""
        lib = cls(root)
        for bank in range(1, 5):
            lib.sounds += _sounds(bank, presets[128 * (bank - 1):128 * bank])
        lib.favorites = lib._read_favorites()
        return lib

    @classmethod
    def load(cls, root) -> "Library":
        root = pathlib.Path(root)
        found, path = presets(root), factory_file(root)
        if not found:
            raise LibraryError(f"{path.name} is missing or damaged. It holds the 512 factory sounds. Start the QS7 Workbench and let it "
                               f"read them out of your QS7, or copy the file back into {path.parent}.")
        lib = cls.of(root, found)
        real = [p for p in (root / "backups").glob("*.syx") if not p.name.startswith("SIMULATED")]
        for path in sorted(real, key=lambda p: saved_on(p)[0], reverse=True):
            try:
                user = read_user_bank(path)
            except OSError:
                continue
            if user:
                lib.use_user_bank(user, f"the backup of {saved_on(path)[1]}")
                break
        return lib

    def use_user_bank(self, programs: Sequence[bytes], when: str) -> None:
        if len(programs) != 128 or any(len(p) != SIZE for p in programs):
            raise LibraryError("Some of the User bank is missing, so the one from before is still shown.")
        self.sounds = _sounds(0, programs) + [s for s in self.sounds if s.bank]
        self.user_from = when

    def get(self, bank: int, number: int) -> Sound | None:
        return next((s for s in self.sounds if (s.bank, s.number) == (bank, number)), None)

    def find(self, text: str = "", kind: str | None = None, bank: int | None = None, favorites: bool = False) -> list[Sound]:
        """Sounds that have every word he typed in the name, or as the number."""
        words = text.casefold().split()

        def fits(s: Sound) -> bool:
            digits = f"{s.number:03d}"
            return all(w in s.name.casefold() or digits.startswith(w) or w == str(s.number) for w in words)

        return [s for s in self.sounds if (kind is None or s.kind == kind) and (bank is None or s.bank == bank)
                and (not favorites or (s.bank, s.number) in self.favorites) and fits(s)]

    def toggle_favorite(self, sound: Sound) -> None:
        try:
            if self._favorites_unread:          # another program had it at the start, so look again before writing over it
                self.favorites = self._read_favorites()
            if self._favorites_unread:
                raise OSError
            wanted = self.favorites ^ {(sound.bank, sound.number)}
            replace_text(self._favorites_file, json.dumps(sorted(wanted)))
        except OSError:
            raise LibraryError(f"The favorite could not be saved in {self._favorites_file.parent}. "
                               "Check that the folder can be written to.") from None
        self.favorites = wanted

    def _read_favorites(self) -> set[tuple[int, int]]:
        """A damaged file counts as no favorites, and a copy of it is kept."""
        self._favorites_unread = False
        try:
            found = {(bank, number) for bank, number in json.loads(self._favorites_file.read_text(encoding="utf-8"))}
            if all(type(n) is int for pair in found for n in pair):
                return found
        except FileNotFoundError:
            return set()
        except OSError:
            self._favorites_unread = True
            return set()
        except (ValueError, TypeError, RecursionError):
            pass
        try:
            shutil.copyfile(self._favorites_file, self._favorites_file.with_name("favorites.damaged.json"))
        except OSError:
            self._favorites_unread = True
        return set()


def wave_groups() -> list[tuple[str, list[str | None]]]:
    """Group names with their waveforms. Sample 1 is the first in the list. None: the name is not known."""
    return WAVES


def wave_name(group: int, sample: int) -> str:
    if not sample:
        return "Off"
    name, waves = WAVES[group] if group < len(WAVES) else (f"Group {group}", [])
    return (waves[sample - 1] if sample <= len(waves) else None) or f"{name}, sample {sample}"
