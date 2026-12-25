"""A project: one QS7 mix and the full contents of its sounds, held as the QS7's own bytes.

Undo, what changed since the last save, versions and the file are here. Nothing here talks to the QS7.
Parts are 0 to 15, layers 0 to 3 or None for the part's own settings, and numbers are the ones the QS7 stores.
"""
from __future__ import annotations

import base64
import dataclasses
import datetime
import itertools
import json
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import codec as c
from . import words
from .files import replace_text
from .library import Sound, origin, wave_name

FORMAT, VERSION = "qs7-project", 1
LOW, HIGH = "Range/Low Limit", "Range/High Limit"
NUMBER, BANK = "Program/Number", "Program/Bank"
TYPE, GROUP, SAMPLE = "Voice/Sound Type", "Voice/Sample Group", "Voice/Sample"
# what a Change says when it is not about one setting
NAME, EFFECTS, ADDED, REMOVED, MOVED, SOUND = "Name", "Effects", "Added", "Removed", "Moved", "Sound"
KIT, OTHER = "Drum kit", "Other settings"
START = {"Level/Enable": 1, "Level/Volume": 99, "Level/Pan": 3, "Level/Effect Level": 100, "Level/Effect Bus": 4,
         "Pitch/Octave": 2, "Pitch/Semitone": 12, HIGH: 127, "Keyboard/MIDI/MIDI In": 1, "Keyboard/MIDI/Keyboard": 1,
         "Controllers/Wheels": 1, "Controllers/Aftertouch": 1, "Controllers/Sustain Pedal": 1,
         "Controllers/Sliders and Pedals": 1}


class ProjectError(Exception):
    """Something he can be told as it stands."""


@dataclass(frozen=True)
class Part:
    uid: int            # stays with the part wherever it is moved
    channel: bytes      # its 8 bytes of the mix
    program: bytes      # its whole sound, 350 bytes

    def get(self, key: str, layer: int | None = None) -> int:
        f = words.field(layer, key)
        if layer is None:
            return c.get(self.channel, f["bit"], f["bits"])
        return c.get(self.program, c.SOUND_BITS[layer] + f["bit"], f["bits"])

    def put(self, key: str, raw: int, layer: int | None = None) -> "Part":
        f = words.field(layer, key)
        if layer is None:
            return dataclasses.replace(self, channel=c.put(self.channel, f["bit"], f["bits"], raw))
        return dataclasses.replace(self, program=c.put(self.program, c.SOUND_BITS[layer] + f["bit"], f["bits"], raw))

    @property
    def bank(self) -> int:
        return self.get(BANK)

    @property
    def number(self) -> int:
        return self.get(NUMBER)

    @property
    def name(self) -> str:
        return c.program_name(self.program) or "No name"

    @property
    def on(self) -> bool:
        return bool(self.get("Level/Enable"))

    @property
    def origin(self) -> str:
        return origin(self.bank, self.number)

    @property
    def place(self) -> tuple[int, int, int]:
        """Where the sound came from: bank, number and the letters of its name."""
        return self.bank, self.number, c.get(self.program, c.PROGRAM_NAME_BIT, 70)


def _new_part(uid: int, sound: Sound, **settings) -> Part:
    part = Part(uid, bytes(8), sound.data).put(BANK, sound.bank).put(NUMBER, sound.number)
    for key, raw in (START | settings).items():
        part = part.put(key, raw)
    return part


NOBODY = _new_part(0, Sound(0, 0, "", "", b"")).put("Level/Enable", 0).channel      # an empty part, off


def parts_on(mix: bytes) -> int:
    """How many parts of a mix sound, whoever made it."""
    bit = words.field(None, "Level/Enable")["bit"]
    return sum(c.get(mix[10 + 8 * i:18 + 8 * i], bit, 1) for i in range(16))


@dataclass(frozen=True)
class State:
    title: str
    common: bytes                       # the mix's first 10 bytes, with its name
    parts: tuple[Part | None, ...]      # always 16
    effects: bytes | None               # None: leave the QS7's as they are

    @property
    def mix(self) -> bytes:
        return self.common + b"".join(p.channel if p else NOBODY for p in self.parts)

    @property
    def programs(self) -> tuple[bytes | None, ...]:
        return tuple(p.program if p else None for p in self.parts)

    def find(self, uid: int) -> int | None:
        return next((i for i, p in enumerate(self.parts) if p and p.uid == uid), None)

    def with_part(self, at: int, part: Part | None) -> "State":
        return dataclasses.replace(self, parts=self.parts[:at] + (part,) + self.parts[at + 1:])


@dataclass(frozen=True)
class Change:
    """One difference from the last save. uid 0 and part -1 are the project itself."""
    uid: int
    part: int
    layer: int | None
    key: str
    where: str
    what: str
    old: str
    new: str


@dataclass(frozen=True)
class Version:
    name: str
    when: str       # 2026-12-24 17:30
    state: State


def fit(title: str) -> str:
    """The title in the QS7's 10 plain characters."""
    plain = unicodedata.normalize("NFKD", title.translate(words.PLAIN))
    parts = "".join(ch for ch in plain if " " <= ch <= "~").split()
    if len(" ".join(parts)) <= 10:
        return " ".join(parts) or "Project"
    parts = [p[0].upper() + p[1:] for p in parts]
    for i in reversed(range(len(parts))):
        for at in reversed(range(1, len(parts[i]))):
            if len("".join(parts)) > 10 and parts[i][at] in "aeiouAEIOU":
                parts[i] = parts[i][:at] + parts[i][at + 1:]
    return "".join(parts)[:10]


# comparing two states of the same part

def _bits(fields) -> int:
    return sum(((1 << f["bits"]) - 1) << f["bit"] for f in fields)


CHANNEL_REST = ~_bits(words.PART.values()) & ((1 << 64) - 1)
LAYER, LAYER_KNOWN = (1 << 680) - 1, _bits(words.LAYER.values())


def _rest(old: Part, new: Part) -> tuple[int, int]:
    """The bits of a part and of its sound that no other change covers."""
    if old.place != new.place:
        return CHANNEL_REST, 0
    program = ((1 << 2800) - 1) & ~(((1 << 70) - 1) << c.PROGRAM_NAME_BIT)
    for layer, start in enumerate(c.SOUND_BITS):
        program &= ~((LAYER if old.get(TYPE, layer) or new.get(TYPE, layer) else LAYER_KNOWN) << start)
    return CHANNEL_REST, program


def _take(data: bytes, source: bytes, mask: int) -> bytes:
    """data, with the bits in the mask from source."""
    a, b = int.from_bytes(data, "little"), int.from_bytes(source, "little")
    return (a & ~mask | b & mask).to_bytes(len(data), "little")


def _first_difference(*pairs: tuple[str, str]) -> tuple[str, str]:
    return next((pair for pair in pairs if pair[0] != pair[1]), ("old", "new"))


def _differences(at: int, old: Part, new: Part) -> Iterator[Change]:
    """What changed inside a part. Each change covers its own bits, and together they cover every bit."""
    def change(key: str, what: str, was: str, now: str, layer: int | None = None) -> Change:
        where = f"Part {at + 1} {new.name}" + ("" if layer is None else f", Sound {layer + 1}")
        return Change(new.uid, at, layer, key, where, what, was, now)

    if old.place != new.place:
        yield change("", SOUND, *_first_difference((old.name, new.name), (old.origin, new.origin)))
    for key in words.keys(None):
        was, now = old.get(key), new.get(key)
        if was != now and key not in (BANK, NUMBER):
            yield change(key, words.label(None, key), words.text(None, key, was), words.text(None, key, now))
    channel, program = _rest(old, new)
    if _take(new.channel, old.channel, channel) != new.channel or _take(new.program, old.program, program) != new.program:
        yield change("", OTHER, "old", "new")
    if old.place != new.place:
        return
    for layer, start in enumerate(c.SOUND_BITS):
        if c.get(old.program, start, 680) == c.get(new.program, start, 680):
            continue
        kits = old.get(TYPE, layer), new.get(TYPE, layer)
        if all(kits):
            yield change("", KIT, "old", "new", layer)
        elif any(kits):     # every bit after this one means something else now
            yield change(TYPE, words.label(layer, TYPE), *(words.text(layer, TYPE, k) for k in kits), layer)
        else:
            for key in words.keys(layer):
                was, now = old.get(key, layer), new.get(key, layer)
                if key == SAMPLE and (was, old.get(GROUP, layer)) != (now, new.get(GROUP, layer)):
                    groups = old.get(GROUP, layer), new.get(GROUP, layer)
                    yield change(key, words.label(layer, key), *_first_difference(
                        (wave_name(groups[0], was), wave_name(groups[1], now)),
                        tuple(words.text(layer, GROUP, g) for g in groups)), layer)
                elif was != now and key not in (GROUP, SAMPLE):
                    yield change(key, words.label(layer, key), words.text(layer, key, was), words.text(layer, key, now), layer)


def _put_back(change: Change, old: Part, new: Part) -> Part:
    """The part as it is, with one change as it was."""
    layer = change.layer
    if change.what == SOUND and not change.key:
        return dataclasses.replace(new.put(BANK, old.bank).put(NUMBER, old.number), program=old.program)
    if change.what == OTHER and not change.key:
        channel, program = _rest(old, new)
        return Part(new.uid, _take(new.channel, old.channel, channel), _take(new.program, old.program, program))
    if not change.key or change.key == TYPE:
        return dataclasses.replace(new, program=_take(new.program, old.program, LAYER << c.SOUND_BITS[layer]))
    part = new.put(change.key, old.get(change.key, layer), layer)
    if change.key == SAMPLE:
        part = part.put(GROUP, old.get(GROUP, layer), layer)
    for low, high in ((LOW, HIGH), (f"Amp/{LOW}", f"Amp/{HIGH}")):      # of the part, and of a layer
        if change.key in (low, high):
            ends = part.get(low, layer), part.get(high, layer)
            if ends[0] > ends[1] and ends != (old.get(low, layer), old.get(high, layer)):
                part = part.put(high if change.key == low else low, part.get(change.key, layer), layer)
    return part


class Project:
    def __init__(self, now: State, saved: State | None = None, path: Path | None = None, versions: Sequence[Version] = ()):
        self.now, self.saved, self.path = now, saved or now, path
        self.versions = list(versions)
        self.listeners: list[Callable[[], None]] = []       # called after every change to anything here
        self._saved_versions = list(versions)
        self._undo: list[tuple[str, State]] = []            # what was done, and the state before it
        self._redo: list[tuple[str, State]] = []
        self._gesture: object = None
        self._compared: dict[int, tuple[int, Part, Part, list[Change]]] = {}    # by part, so a drag compares only one again
        self._last_uid = max((p.uid for s in (self.now, self.saved, *(v.state for v in versions)) for p in s.parts if p), default=0)

    @classmethod
    def empty(cls, title: str = "New project") -> "Project":
        title = " ".join(title.split()) or "New project"
        return cls(State(title, c.put_name(bytes(10), c.MIX_NAME_BIT, fit(title)), (None,) * 16, None))

    @classmethod
    def from_qs7(cls, title: str, mix: bytes, programs: Sequence[bytes | None], effects: bytes | None) -> "Project":
        """What the QS7 holds, byte for byte. Parts that are off become empty."""
        parts = []
        for i, program in enumerate(programs):
            channel = mix[10 + 8 * i:18 + 8 * i]
            on = c.get(channel, words.field(None, "Level/Enable")["bit"], 1)
            if on and program is None:
                raise ProjectError(f"The sound of part {i + 1} did not arrive from the QS7. Try again.")
            parts.append(Part(i + 1, channel, program) if on else None)
        return cls(State(" ".join(title.split()) or "New project", mix[:10], tuple(parts), effects))

    # undo

    def _do(self, label: str, state: State, gesture: object = None) -> None:
        if state == self.now:
            return
        joins = self._joins(gesture)
        if not joins:
            self._undo.append((label, self.now))
        self._redo.clear()
        self.now, self._gesture = state, gesture
        if joins and self._undo[-1][1] == state:    # the drag is back where it began
            self._undo.pop()
            self._gesture = None
        self._tell()

    def _joins(self, gesture: object) -> bool:
        return gesture is not None and gesture == self._gesture

    def _step(self, source: list, target: list) -> str | None:
        if not source:
            return None
        label, state = source.pop()
        target.append((label, self.now))
        self.now, self._gesture = state, None
        self._tell()
        return label

    def undo(self) -> str | None:
        """Takes back the last step and says what it was. None: there was nothing."""
        return self._step(self._undo, self._redo)

    def redo(self) -> str | None:
        return self._step(self._redo, self._undo)

    @property
    def undo_label(self) -> str | None:
        return self._undo[-1][0] if self._undo else None

    @property
    def redo_label(self) -> str | None:
        return self._redo[-1][0] if self._redo else None

    def _tell(self) -> None:
        for listener in list(self.listeners):
            listener()

    # changing it

    def _part(self, at: int) -> Part | None:
        if at not in range(16):
            raise IndexError(f"there is no part {at}, they are 0 to 15")
        return self.now.parts[at]

    def _used(self, at: int) -> Part:
        part = self._part(at)
        if part is None:
            raise ProjectError(f"Part {at + 1} is empty.")
        return part

    def get(self, part: int, key: str, layer: int | None = None) -> int:
        return self._used(part).get(key, layer)

    def set(self, part: int, key: str, raw: int, layer: int | None = None, gesture: object = None) -> None:
        """Change one setting. The same gesture again and again, not None, is one undo step."""
        p = self._used(part)
        if raw == p.get(key, layer):
            return      # a real sound's number may be above the legal top, and stays until he changes it
        if layer is None and key in (LOW, HIGH):
            return self.set_range(part, *((raw, p.get(HIGH)) if key == LOW else (p.get(LOW), raw)), gesture)
        where = f"Part {part + 1} {p.name}"
        if layer is not None:
            if key != TYPE and p.get(TYPE, layer):
                raise ProjectError(f"Sound {layer + 1} of {p.name} is a drum kit. Its inside cannot be changed here.")
            where += f", Sound {layer + 1}"
        raw = max(0, min(words.field(layer, key)["max"], raw))
        self._do(f"{where}, {words.label(layer, key)}", self.now.with_part(part, p.put(key, raw, layer)), gesture)

    def set_wave(self, part: int, layer: int, group: int, sample: int, gesture: object = None) -> None:
        """Another waveform: its group and its number in one step."""
        p = self._used(part)
        if p.get(TYPE, layer):
            raise ProjectError(f"Sound {layer + 1} of {p.name} is a drum kit. Its inside cannot be changed here.")
        new = p.put(GROUP, group, layer).put(SAMPLE, sample, layer)
        if new != p:
            self._do(f"Part {part + 1} {p.name}, Sound {layer + 1}, {words.label(layer, SAMPLE)}", self.now.with_part(part, new), gesture)

    def set_range(self, part: int, low: int, high: int, gesture: object = None) -> None:
        """Set both ends of the key range. An end pulled past the other takes it along."""
        p = self._used(part)
        low, high = (max(0, min(127, n)) for n in (low, high))
        now = p.get(LOW), p.get(HIGH)
        if (low, high) == now:
            return
        if low > high:      # the end being pulled is the only one that differs, from the drag's start or from now
            first = self._undo[-1][1].parts[part] if self._joins(gesture) else p
            starts = (first.get(LOW), first.get(HIGH)), now
            low_pulled = next((low != a for a, b in starts if (low != a) != (high != b)), True)
            low, high = (low, low) if low_pulled else (high, high)
        self._do(f"Part {part + 1} {p.name}, Key range", self.now.with_part(part, p.put(LOW, low).put(HIGH, high)), gesture)

    def add(self, part: int, sound: Sound, low: int = 0, high: int = 127, keys: bool = True) -> None:
        """Put a sound in an empty part. keys: the QS7's own keys play it, not only the computer."""
        if used := self._part(part):
            raise ProjectError(f"Part {part + 1} already has {used.name}.")
        low, high = sorted(max(0, min(127, n)) for n in (low, high))
        self._last_uid += 1
        new = _new_part(self._last_uid, sound, **{LOW: low, HIGH: high, "Keyboard/MIDI/Keyboard": int(keys)})
        self._do(f"Add {new.name} to part {part + 1}", self.now.with_part(part, new))

    def replace(self, part: int, sound: Sound) -> None:
        """Another sound in the same part, which keeps its volume, pan, keys and the rest."""
        p = self._part(part)
        if p is None:
            return self.add(part, sound)
        new = dataclasses.replace(p.put(BANK, sound.bank).put(NUMBER, sound.number), program=sound.data)
        self._do(f"Swap {p.name} for {new.name}", self.now.with_part(part, new))

    def remove(self, part: int) -> None:
        if p := self._part(part):
            self._do(f"Remove {p.name}", self.now.with_part(part, None))

    def move(self, src: int, dst: int) -> None:
        """Move a part, or swap the two if the other is used."""
        moving, there = self._part(src), self._part(dst)
        if moving and src != dst:
            label = f"Swap parts {src + 1} and {dst + 1}" if there else f"Move part {src + 1} to {dst + 1}"
            self._do(label, self.now.with_part(src, there).with_part(dst, moving))

    def rename(self, title: str) -> None:
        if title := " ".join(title.split()):
            common = c.put_name(self.now.common, c.MIX_NAME_BIT, fit(title))
            self._do("Rename the project", dataclasses.replace(self.now, title=title, common=common))

    # since the last save

    @property
    def dirty(self) -> bool:
        """Would closing now lose anything? A version kept since the last save counts too."""
        return self.now != self.saved or self.versions != self._saved_versions

    def changes(self) -> list[Change]:
        """Everything that differs from the last save, in the order of the parts. Empty exactly when nothing does."""
        old, new, out = self.saved, self.now, []
        if (old.title, old.common) != (new.title, new.common):
            out.append(Change(0, -1, None, "", "Project", NAME, *_first_difference(
                (old.title, new.title), (c.mix_name(old.common), c.mix_name(new.common)))))
        if old.effects != new.effects:
            out.append(Change(0, -1, None, "", "Project", EFFECTS, "old" if old.effects else "not set",
                              "new" if new.effects else "not set"))
        for i, (was, now) in enumerate(zip(old.parts, new.parts)):
            if was and new.find(was.uid) is None:
                out.append(Change(was.uid, i, None, "", f"Part {i + 1} {was.name}", REMOVED, was.name, "empty"))
            if now is None:
                continue
            at, where = old.find(now.uid), f"Part {i + 1} {now.name}"
            if at is None:
                out.append(Change(now.uid, i, None, "", where, ADDED, "empty", now.name))
                continue
            if at != i:
                out.append(Change(now.uid, i, None, "", where, MOVED, str(at + 1), str(i + 1)))
            seen = self._compared.get(now.uid)
            if not seen or seen[0] != i or seen[1] is not old.parts[at] or seen[2] is not now:
                seen = self._compared[now.uid] = i, old.parts[at], now, list(_differences(i, old.parts[at], now))
            out += seen[3]
        return out

    def was(self, part: int, key: str, layer: int | None = None) -> int | None:
        """The last saved number of a setting if it differs. None for a part or a sound that is new since then."""
        p = self._part(part)
        at = self.saved.find(p.uid) if p else None
        if at is None:
            return None
        old = self.saved.parts[at]
        if layer is not None and (old.place != p.place or key != TYPE and (old.get(TYPE, layer) or p.get(TYPE, layer))):
            return None
        raw = old.get(key, layer)
        return None if raw == p.get(key, layer) else raw

    def revert(self, change: Change) -> None:
        """Put one change back, wherever its part is now. A change that is no longer there does nothing."""
        same = [(x.uid, x.layer, x.key, x.what) for x in self.changes()]
        if (change.uid, change.layer, change.key, change.what) not in same:
            return
        old, new = self.saved, self.now
        at, here = old.find(change.uid), new.find(change.uid)
        what = None if change.key else change.what
        if what == EFFECTS:
            state = dataclasses.replace(new, effects=old.effects)
        elif what == NAME:
            state = dataclasses.replace(new, title=old.title, common=old.common)
        elif what == ADDED:
            state = new.with_part(here, None)
        elif what == MOVED:
            state = new.with_part(here, new.parts[at]).with_part(at, new.parts[here])
        elif what == REMOVED:
            state = self._seated(at)
        else:
            state = new.with_part(here, _put_back(change, old.parts[at], new.parts[here]))
        self._do(f"Put back {change.where}, {change.what}", state)

    def _seated(self, at: int) -> State:
        """A removed part back in its place. What is there now goes where it was saved, or to the first empty part."""
        state, guest = self.now.with_part(at, self.saved.parts[at]), self.now.parts[at]
        if guest:
            free = [i for i, p in enumerate(state.parts) if p is None]
            if not free:
                raise ProjectError("All 16 parts are in use. Remove one first, then undo this.")
            home = self.saved.find(guest.uid)
            state = state.with_part(home if home in free else free[0], guest)
        return state

    def revert_all(self) -> None:
        self._do("Put it all back", self.saved)

    # versions

    def free_version(self) -> str:
        """A name for the next version that none of them has."""
        taken = {v.name for v in self.versions}
        return next(name for i in itertools.count(len(taken) + 1) if (name := f"Version {i}") not in taken)

    def keep_version(self, name: str) -> None:
        name = " ".join(name.split()) or self.free_version()
        self.versions.append(Version(name, f"{datetime.datetime.now():%Y-%m-%d %H:%M}", self.now))
        self._tell()

    def restore_version(self, i: int) -> None:
        self._do(f"Go back to {self.versions[i].name}", self.versions[i].state)

    def delete_version(self, i: int) -> None:
        del self.versions[i]
        self._tell()

    # the file

    def save(self, path: Path | str | None = None) -> None:
        path = Path(path) if path else self.path
        if path is None:
            raise ProjectError("This project has no file yet. Choose where to save it.")
        try:
            replace_text(path, self._text())
        except OSError:
            raise ProjectError(f"{path.name} could not be saved in {path.parent}. "
                               "Check that the folder can be written to, or save it somewhere else.") from None
        self.path, self.saved, self._saved_versions, self._gesture = path, self.now, list(self.versions), None
        self._tell()

    def to_text(self) -> str:
        """The whole project as text. Unsaved work stays marked as unsaved, unlike in a saved file."""
        return self._text(**{"saved": _state_out(self.saved)} if self.dirty else {})

    def _text(self, **more) -> str:
        versions = [{"name": v.name, "when": v.when, "state": _state_out(v.state)} for v in self.versions]
        return json.dumps({"format": FORMAT, "version": VERSION, "project": _state_out(self.now), "versions": versions, **more}, indent=1)

    @classmethod
    def load(cls, path: Path | str) -> "Project":
        path = Path(path)
        try:
            blob = path.read_bytes()
        except FileNotFoundError:
            raise ProjectError(f"{path.name} is not in {path.parent} any more.") from None
        except OSError:
            raise ProjectError(f"{path.name} could not be read. Another program may be using it.") from None
        project = cls._read(blob, path.name)
        project.path = path
        return project

    @classmethod
    def from_text(cls, text: str) -> "Project":
        return cls._read(text, "This file")

    @classmethod
    def _read(cls, text: str | bytes, name: str) -> "Project":
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or data.get("format") != FORMAT:
                raise ProjectError(f"{name} is not a QS7 Workbench project.")
            if type(data["version"]) is not int or data["version"] < 1:
                raise ValueError("version")
            if data["version"] > VERSION:
                raise ProjectError(f"{name} was made by a newer QS7 Workbench, so this one cannot open it.")
            versions = [Version(_text_in(v["name"]), _text_in(v["when"]), _state_in(v["state"])) for v in data["versions"]]
            project = cls(_state_in(data["project"]), _state_in(data["saved"]) if "saved" in data else None, versions=versions)
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ProjectError(f"{name} is damaged and cannot be opened.") from None
        if "saved" in data:
            project._saved_versions = []
        return project


def _state_out(state: State) -> dict:
    b64 = lambda data: base64.b64encode(data).decode("ascii")
    parts = [p and {"uid": p.uid, "channel": b64(p.channel), "program": b64(p.program)} for p in state.parts]
    return {"title": state.title, "common": b64(state.common), "parts": parts,
            "effects": None if state.effects is None else b64(state.effects)}


def _text_in(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("text")
    return value


def _bytes_in(value, size: int) -> bytes:
    data = base64.b64decode(value, validate=True)
    if len(data) != size:
        raise ValueError("length")
    return data


def _state_in(d: dict) -> State:
    parts = tuple(p and Part(p["uid"], _bytes_in(p["channel"], 8), _bytes_in(p["program"], 350)) for p in d["parts"])
    uids = [p.uid for p in parts if p]
    if len(parts) != 16 or any(type(u) is not int or u < 1 for u in uids) or len(set(uids)) != len(uids):
        raise ValueError("parts")
    if any(p is not None and not isinstance(p, Part) for p in parts):
        raise ValueError("parts")
    return State(_text_in(d["title"]), _bytes_in(d["common"], 10), parts,
                 None if d["effects"] is None else _bytes_in(d["effects"], 65))
