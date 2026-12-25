"""What the controller does with a QS7: switch, read back, compare, undo, back up. No interface code here."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import pathlib
import threading
import time

from . import codec as c
from .files import replace_text, write_new
from .link import Link, LinkError, NoReply

PRESET_MIXES = c.REFERENCE / "preset_mixes.json"
MODE = {"prog": 0, "mix": 1}
ON = 1

# Seen on hardware: asking for the sound too early gets the old one and holds up the load, so wait before the first look.
# Together they outlast the slowest mix seen, about 1.2 seconds.
LOOKS = (0.2, 0.3, 0.8)
EDIT_GAP, MODE_GAP, DUMP_GAP = 0.05, 0.07, 0.25
SOON = 0.4      # Global answers in about 25 ms, so silence for this long means trouble
GENERAL_MIDI = "General MIDI is On in the QS7's Global settings, so it ignores bank changes."


@dataclasses.dataclass
class Setup:
    """How this QS7 switches sounds. The defaults are what worked on the one this was made with, on 2026-12-24."""
    channel: int = 2                # 1 to 16
    program_select: int = ON        # MIDI Program Select, raw, while playing programs
    mix_select: int | None = 3      # and mixes. 3 is Channel 2. None: mixes were not seen to switch
    adapter: tuple[str, str] | None = None      # the names of its in and its out. None: the one with USB MIDI in its name

    @classmethod
    def load(cls, path) -> "Setup":
        path = pathlib.Path(path)
        if not path.exists():
            return cls()
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            setup = cls(**{f.name: stored[f.name] for f in dataclasses.fields(cls) if f.name in stored})
            if setup.channel not in range(1, 17):
                raise ValueError
            if setup.adapter is not None:
                if type(setup.adapter) is not list or [type(name) for name in setup.adapter] != [str, str]:
                    raise ValueError
                setup.adapter = tuple(setup.adapter)
            return setup
        except (ValueError, TypeError, AttributeError):
            raise LinkError(f"{path} cannot be read. Run \"find\" to write it again.") from None

    def save(self, path) -> None:
        stored = dataclasses.asdict(self)
        if self.adapter is None:
            del stored["adapter"]
        replace_text(path, json.dumps(stored, indent=1))


class Superseded(Exception):
    """A newer sound was chosen, so this work was dropped."""


@dataclasses.dataclass
class Switched:
    kind: str
    bank: int
    number: int
    key: int
    name: str = ""                  # what the QS7 says it is on. Empty: it did not say
    expected: str | None = None     # None: no name on record
    ok: bool | None = None          # None: sent, but not confirmed. note says why
    note: str = ""
    skipped: bool = False           # a newer choice came in before this one was done
    seconds: float = 0.0


@dataclasses.dataclass
class Snapshot:
    kind: str
    programs: dict[int, bytes]      # 0 in Program mode, 1 to 16 for the mix channels that are on
    mix: bytes | None
    effects: bytes
    glob: bytes

    @property
    def name(self) -> str:
        return c.mix_name(self.mix) if self.mix else c.program_name(self.programs[0])


@dataclasses.dataclass
class Change:
    where: str
    name: str
    old: str
    new: str
    undo: bytes | None = None                   # the message that puts it back, if one message can
    at: tuple[str | int, int, int] | None = None    # "glob", "mix" or a program slot, then first bit and size

    def value(self, s: Snapshot) -> int:
        source, bit, bits = self.at
        return c.get(s.programs[source] if isinstance(source, int) else getattr(s, source), bit, bits)

    def same_sound(self, a: Snapshot, b: Snapshot) -> bool:
        """Is the sound this setting belongs to loaded in both?"""
        source = self.at[0]
        if source == "glob":
            return True
        if a.mix and c.mix_name(a.mix) != c.mix_name(b.mix):
            return False
        return source == "mix" or (source in a.programs and source in b.programs
                                   and c.program_name(a.programs[source]) == c.program_name(b.programs[source]))


def compare(a: Snapshot, b: Snapshot) -> list[Change]:
    if a.kind != b.kind:
        raise ValueError("cannot compare a program with a mix")
    out: list[Change] = []

    def fields(table, source, x, y, start, size, where, mode, sound=0, channel=0):
        mapped = 0
        for f in c.LAYOUT[table]:
            old, new = c.get(x, start + f["bit"], f["bits"]), c.get(y, start + f["bit"], f["bits"])
            mapped |= ((1 << f["bits"]) - 1) << f["bit"]
            if old != new:
                out.append(Change(f"{where} {f['section']}", f["name"], c.shown(f, old), c.shown(f, new),
                                  c.edit_field(mode, f, old + min(f["offset"], 0), sound, channel),
                                  (source, start + f["bit"], f["bits"])))
        if (c.get(x, start, size) ^ c.get(y, start, size)) & ~mapped:
            out.append(Change(where, "A setting not in our tables", "", "changed"))

    def programs(slot, x, y):
        prefix, channel = (f"Channel {slot} ", slot - 1) if slot else ("", 0)
        if c.get(x, 0, 80) != c.get(y, 0, 80):
            out.append(Change(prefix + "Program", "A setting not in our tables", "", "changed"))
        for s, start in enumerate(c.SOUND_BITS):
            where, drum = f"{prefix}Sound {s + 1}", (c.get(x, start, 1), c.get(y, start, 1))
            if drum[0] != drum[1]:      # everything after this bit means something else now
                out.append(Change(f"{where} Voice", "Sound Type", *(("Keyboard", "Drum")[d] for d in drum)))
            elif drum[0]:
                if c.get(x, start, 680) != c.get(y, start, 680):
                    out.append(Change(where, "Drum kit settings", "", "changed"))
            else:
                fields("sound", slot, x, y, start, 680, where, 2, s, channel)

    another = a.name != b.name
    if another:
        out.append(Change("Mix" if a.mix else "Program", "Sound", a.name, b.name))
    elif a.mix:
        fields("mix_common", "mix", a.mix, b.mix, 0, c.MIX_NAME_BIT, "Mix", 1)
        for ch, start in enumerate(c.CHANNEL_BITS):
            fields("mix_channel", "mix", a.mix, b.mix, start, 64, f"Channel {ch + 1}", 1, channel=ch)
    for slot, y in sorted(b.programs.items()) if not another else ():
        x = a.programs.get(slot)
        if x is None:
            out.append(Change(f"Channel {slot} Program", "Sound", "was off, not read", c.program_name(y)))
        elif c.program_name(x) != c.program_name(y):
            out.append(Change(f"Channel {slot} Program", "Sound", c.program_name(x), c.program_name(y)))
        else:
            programs(slot, x, y)
    if a.effects != b.effects and not another:
        out.append(Change("Effects", "Effect settings", "", "changed"))
    named = {f["byte"]: f for f in c.LAYOUT["global"]}
    for i, (old, new) in enumerate(zip(a.glob, b.glob)):
        if old != new and i in named:
            f = named[i]
            out.append(Change("Global", f["name"], c.shown_global(f, old), c.shown_global(f, new),
                              c.edit_field(0, f, c.signed(old) if f["signed"] else old), ("glob", 8 * i, 8)))
        elif old != new:
            out.append(Change("Global", f"Setting {i}, not in our tables", str(old), str(new)))
    return out


class QS7:
    def __init__(self, link: Link, setup: Setup | None = None, sleep=time.sleep):
        self.link, self.setup, self.sleep = link, setup or Setup(), sleep
        self.timeout = 1.5
        self.everywhere = False         # send program changes on all channels, because the known one stopped working
        self.last: tuple | None = None  # kind, bank, number and name of the last sound loaded
        self.newest = 0                 # counts choices, so older work can tell it is out of date
        self._counting = threading.Lock()
        self._running: int | None = None
        self.user_names: dict[tuple[str, int], str] = {}
        self.preset_mixes: dict[str, list] = (
            json.loads(PRESET_MIXES.read_text(encoding="utf-8")) if PRESET_MIXES.exists() else {})

    # stopping early for a newer choice
    @contextlib.contextmanager
    def _turn(self, mine: int):
        with self.link.exclusive:
            outer, self._running = self._running, mine
            try:
                self._check()
                yield
            finally:
                self._running = outer

    def _check(self) -> None:
        if self._running is not None and self._running != self.newest:
            raise Superseded

    def _pause(self, seconds: float) -> None:
        while seconds > 0.001:
            self._check()
            self.sleep(min(seconds, 0.05))
            seconds -= 0.05

    # reading
    def _ask(self, request: bytes, op: int, number: int | None = None, timeout: float | None = None) -> bytes:
        self._check()
        return self.link.ask(request, op, number, timeout or self.timeout)

    def read_global(self) -> bytes:
        return self._ask(c.sysex(c.ASK_GLOBAL), c.GLOBAL, timeout=min(SOON, self.timeout))

    def read_program(self, slot: int = 0) -> bytes:
        """The program being played: 0 in Program mode, 1 to 16 for a mix channel."""
        return self._ask(c.sysex(c.ASK_EDIT_PROGRAM, slot), c.EDIT_PROGRAM, slot)

    def read_mix(self, number: int = c.MIX_EDIT_BUFFER) -> bytes:
        """The mix being played, or a stored User mix."""
        return self._ask(c.sysex(c.ASK_MIX, number), c.MIX, number)

    def read_user_name(self, kind: str, number: int) -> str:
        """The name stored in the User bank. Needs no switching."""
        if kind == "mix":
            return c.mix_name(self.read_mix(number))
        return c.program_name(self._ask(c.sysex(c.ASK_USER_PROGRAM, number), c.USER_PROGRAM, number))

    def sound_name(self, kind: str) -> str:
        return c.mix_name(self.read_mix()) if kind == "mix" else c.program_name(self.read_program())

    def expected_name(self, kind: str, bank: int, number: int, fresh: bool = False) -> str | None:
        if bank == 0:
            if fresh or (kind, number) not in self.user_names:
                self.user_names[kind, number] = self.read_user_name(kind, number)
            return self.user_names[kind, number]
        if kind == "prog":
            return c.FACTORY[c.BANKS[bank]][number]
        names = self.preset_mixes.get(c.BANKS[bank]) or []
        return names[number] if number < len(names) else None

    # settings that decide how it switches
    def set_global(self, name: str, value: int, allow_global: bool = False) -> None:
        """Change one Global setting and confirm it by reading it back."""
        field = c.global_field(name)
        for _ in range(2):
            self.link.send(c.edit_field(0, field, value), allow_global=allow_global)
            self._pause(EDIT_GAP)
            if self.read_global()[field["byte"]] == value & 0xFF:
                return
        raise LinkError(f"The QS7 did not take {name} {c.shown_global(field, value & 0xFF)}.")

    @contextlib.contextmanager
    def keeping_settings(self):
        """Put MIDI Program Select and Master Pitch back afterwards, whatever happens in between. Ends in Program mode."""
        glob = self.read_global()
        kept = {"MIDI Program Select": glob[13], "Master Pitch": c.signed(glob[1])}
        try:
            yield
        except BaseException:       # the QS7 may not be answering, so send without asking
            with contextlib.suppress(LinkError):
                self.select_mode("prog")
                for name, value in kept.items():
                    self.link.send(c.edit_field(0, c.global_field(name), value))
                    self.sleep(EDIT_GAP)
            raise
        self.select_mode("prog")
        glob = self.read_global()
        for name, value in kept.items():
            if glob[c.global_field(name)["byte"]] != value & 0xFF:
                self.set_global(name, value)

    def select_mode(self, kind: str) -> None:
        self.link.send(c.sysex(c.SELECT_MODE, MODE[kind]))
        self._pause(MODE_GAP)

    def _wanted_select(self, kind: str) -> int:
        want = self.setup.mix_select if kind == "mix" else self.setup.program_select
        if want is None:
            raise LinkError("Mixes were not seen to switch on this QS7. Run \"find\" again.")
        return want

    def prepare(self, kind: str) -> None:
        """Get the QS7 ready to follow sound changes, whatever was done on its own panel."""
        want = self._wanted_select(kind)
        if self.read_global()[13] != want:
            self.set_global("MIDI Program Select", want)
        self.select_mode(kind)

    # switching
    def pick(self, bank: int, number: int, channel: int | None = None) -> None:
        ch = (channel or self.setup.channel) - 1
        self.link.send(bytes([0xB0 | ch, 0, bank]))
        self.link.send(bytes([0xC0 | ch, number]))

    def _send_choice(self, bank: int, number: int, key: int | None, everywhere: bool) -> None:
        """The sound, then the key, so the old sound is not heard in the new key."""
        for channel in range(1, 17) if everywhere else (self.setup.channel,):
            self.pick(bank, number, channel)
        if key is not None:
            self.link.send(c.edit_field(0, c.global_field("Master Pitch"), key))

    def load(self, kind: str, bank: int, number: int, expected: str | None, key: int | None = None,
             everywhere: bool = False) -> str:
        """Pick a sound and return the name the QS7 reports. With nothing to expect, two looks have to agree on
        a name other than the one it was on, or it gets the full time."""
        old = self.sound_name(kind) if expected is None else None
        self._send_choice(bank, number, key, everywhere)
        name = before = None
        for pause in LOOKS:
            self._pause(pause)
            name = self.sound_name(kind)
            if name == expected or (expected is None and name == before != old):
                break
            before = name
        return name

    def switch(self, kind: str, bank: int, number: int, key: int = 0) -> Switched:
        """Load a sound and check it. A newer call cuts an older one short, and only the newest waiting one runs.

        Trouble comes back in the result. The sound change is sent even when the QS7 does not answer."""
        if kind not in MODE or bank not in range(5) or number not in range(c.COUNT[kind]) or key not in range(-12, 13):
            raise ValueError(f"no such sound or key: {kind} {bank} {number} {key}")
        started, r = time.perf_counter(), Switched(kind, bank, number, key)
        with self._counting:
            self.newest += 1
            mine = self.newest
        try:
            with self._turn(mine):
                self._switch(r)
        except Superseded:
            r.ok, r.skipped, r.note = None, True, "Skipped for a newer choice."
        r.seconds = time.perf_counter() - started
        return r

    def _switch(self, r: Switched) -> None:
        before, self.last, sent = self.last, None, False
        try:
            glob = self.read_global()
            r.expected = self.expected_name(r.kind, r.bank, r.number)
            for retry in (False, True):
                everywhere = r.kind == "prog" and (self.everywhere or retry)
                if glob[13] != self._wanted_select(r.kind):
                    self.set_global("MIDI Program Select", self._wanted_select(r.kind))
                self.select_mode(r.kind)
                sent = True
                r.name = self.load(r.kind, r.bank, r.number, r.expected, r.key if c.signed(glob[1]) != r.key else None, everywhere)
                if r.bank == 0 and r.name != r.expected:    # it may have been stored again since we learned the name
                    r.expected = self.expected_name(r.kind, r.bank, r.number, fresh=True)
                glob = self.read_global()
                if r.expected is None or r.name == r.expected:
                    break
            if c.signed(glob[1]) != r.key:
                self.set_global("Master Pitch", r.key)
        except NoReply as e:
            if not sent:
                self._send_blind(r)
            r.ok, r.note = None, f"Sent, but not confirmed. {e}"
            return
        except LinkError as e:
            r.ok, r.note = False, str(e)
            return
        if r.expected is None:
            r.note = "No name on record to compare with."
        elif r.name != r.expected:
            r.ok = False
            r.note = GENERAL_MIDI if glob[17] else "The QS7 answers but did not follow the sound change."
            return
        elif before and before[0] == r.kind and before[3] == r.name and before[1:3] != (r.bank, r.number):
            r.note = "The sound before this one has the same name, so the name cannot prove the change."
        else:
            r.ok = True
            if everywhere and not self.everywhere:
                self.everywhere = True
                r.note = "Took a second try, on all MIDI channels. Its channel may have been changed with the PAGE buttons."
        self.last = (r.kind, r.bank, r.number, r.name)

    def _send_blind(self, r: Switched) -> None:
        """Only the QS7's answers may be missing, so give it everything it needs without asking."""
        self.link.send(c.edit_field(0, c.global_field("MIDI Program Select"), self._wanted_select(r.kind)))
        self._pause(EDIT_GAP)
        self.select_mode(r.kind)
        self._send_choice(r.bank, r.number, r.key, r.kind == "prog" and self.everywhere)

    # what changed
    def snapshot(self, kind: str) -> Snapshot:
        """Everything about the sound being played. Raises Superseded if a newer sound is chosen meanwhile."""
        with self._turn(self.newest):
            for _ in range(3):
                s = self._read_all(kind)
                if self._which(s.mix or s.programs[0]) == self._which(self.read_mix() if s.mix else self.read_program()):
                    return s
            raise LinkError("The sound on the QS7 kept changing while it was being read.")

    @staticmethod
    def _which(data: bytes) -> tuple:
        """What tells one loaded sound from another. Settings are left out, since a slider may be moving."""
        if len(data) == c.DATA_SIZE[c.MIX]:
            return c.mix_name(data), *(c.get(data, start, 11) for start in c.CHANNEL_BITS)   # each channel's number and bank
        return (c.program_name(data),)

    def _read_all(self, kind: str) -> Snapshot:
        mix, enable = self.read_mix() if kind == "mix" else None, c.find_field("mix_channel", "Level", "Enable")
        slots = [0] if mix is None else [ch + 1 for ch, start in enumerate(c.CHANNEL_BITS)
                                         if c.get(mix, start + enable["bit"], 1)]
        programs = {slot: self.read_program(slot) for slot in slots}
        effects = self._ask(c.sysex(c.ASK_EDIT_EFFECTS, MODE[kind]), c.EDIT_EFFECTS, MODE[kind])
        return Snapshot(kind, programs, mix, effects, self.read_global())

    @staticmethod
    def changes(base: Snapshot, now: Snapshot) -> list[Change]:
        return compare(base, now)

    def undo(self, change: Change, base: Snapshot) -> bool:
        """Put one setting back. True only if reading it again shows it went back. Sends nothing if the setting
        belongs to a sound that is no longer loaded."""
        if change.undo is None:
            return False
        with self.link.exclusive:
            self.select_mode(base.kind)
            if not change.same_sound(base, self.snapshot(base.kind)):
                return False
            self.link.send(change.undo, allow_global=True)
            self._pause(EDIT_GAP)
            now = self.snapshot(base.kind)
            return change.same_sound(base, now) and change.value(now) == change.value(base)

    def restore(self, base: Snapshot) -> list[Change]:
        """Put everything back as it was in the snapshot, in temporary memory only. Returns what is still different."""
        with self.link.exclusive:
            self.select_mode(base.kind)
            if base.mix:
                self.link.send(c.dump(c.MIX, c.MIX_EDIT_BUFFER, base.mix))
                self._pause(DUMP_GAP)
            for slot, data in base.programs.items():
                self.link.send(c.dump(c.EDIT_PROGRAM, slot, data))
                self._pause(DUMP_GAP)
            self.link.send(c.dump(c.EDIT_EFFECTS, MODE[base.kind], base.effects))
            self._pause(DUMP_GAP)
            now = self.read_global()
            for f in c.LAYOUT["global"]:
                old = base.glob[f["byte"]]
                if now[f["byte"]] != old:
                    try:
                        self.set_global(f["name"], c.signed(old) if f["signed"] else old, allow_global=True)
                    except NoReply:
                        raise
                    except LinkError:
                        pass        # one that will not go back shows up in what is returned
            return compare(base, self.snapshot(base.kind))

    # backup
    def backup(self, path, progress=None) -> dict[int, int]:
        """Save the whole User bank and Global to a new .syx file. Writes nothing unless every part arrived."""
        path = pathlib.Path(path)
        if path.exists():
            raise FileExistsError(f"{path} already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        parts: dict[tuple[int, int], bytes] = {}
        heard, done = threading.Event(), threading.Event()

        def hear(m: bytes) -> None:
            if c.is_qs7(m) and m[5] in (c.USER_PROGRAM, c.MIX, c.USER_EFFECTS, c.GLOBAL):
                parts[m[5], m[6]] = m
                heard.set()
                if progress:
                    progress(len(parts))
                if m[5] == c.GLOBAL:
                    done.set()

        with self.link.exclusive:
            self.link.listeners.append(hear)
            try:
                self.link.send(c.sysex(c.ASK_ALL))
                while not done.is_set() and heard.wait(self.timeout * 4):
                    heard.clear()
                    done.wait(0.05)
            finally:
                self.link.listeners.remove(hear)
        want = [(c.USER_PROGRAM, i) for i in range(128)] + [(c.MIX, i) for i in range(100)]
        want += [(c.USER_EFFECTS, i) for i in range(128)] + [(c.GLOBAL, 0)]
        if set(parts) != set(want):
            raise LinkError(f"The backup is incomplete, {len(parts)} of {len(want)} parts arrived, so nothing was saved. "
                            "Try again without touching the QS7.")
        write_new(path, b"".join(parts.values()))
        return {op: sum(k[0] == op for k in parts) for op in (c.USER_PROGRAM, c.MIX, c.USER_EFFECTS, c.GLOBAL)}

    # working out how it switches
    def find_setup(self, say=lambda text: None) -> Setup | None:
        """Send a different sound on each channel and see which one it lands on. The QS7's settings go back as they
        were either way. Returns None, and keeps the setup in use, if nothing works."""
        kept, found = self.setup, None
        try:
            with self.link.exclusive, self.keeping_settings():
                found = self._find_setup(say)
        finally:
            self.setup = found or kept
        if found:
            self.everywhere = False
        return found

    def _find_setup(self, say) -> Setup | None:
        glob, names = self.read_global(), c.FACTORY["Preset 1"]
        if glob[17]:
            say(GENERAL_MIDI)
        for select in dict.fromkeys((ON, glob[13])):
            self.setup = dataclasses.replace(self.setup, program_select=select, mix_select=None)
            self.prepare("prog")
            for ch in range(1, 17):
                self.pick(1, 19 + ch, ch)
                self.sleep(0.015)
            self.sleep(0.5)
            landed = self.sound_name("prog")
            say(f"MIDI Program Select {self._select_text(select)}: the QS7 landed on {landed}")
            if landed not in names[20:36]:
                continue
            self.setup = dataclasses.replace(self.setup, channel=names.index(landed, 20) - 19)
            if all(self.load("prog", 1, n, names[n]) == names[n] for n in (64, 5, 53)):
                say(f"Programs switch on channel {self.setup.channel}")
                self.setup.mix_select = self._find_mix_select(say)
                return self.setup
        return None

    def _find_mix_select(self, say) -> int | None:
        stored = {}
        for n in (3, 7, 12, 20, 31, 40):
            stored.setdefault(self.read_user_name("mix", n), n)
            if len(stored) == 2:
                break
        for select in (self.setup.channel + 1, ON):
            self.setup.mix_select = select
            self.prepare("mix")
            if len(stored) == 2 and all(self.load("mix", 0, n, name) == name for name, n in stored.items()):
                say(f"Mixes switch with MIDI Program Select {self._select_text(select)}")
                return select
        say("Mixes did not switch")
        return None

    @staticmethod
    def _select_text(raw: int) -> str:
        return c.shown_global(c.global_field("MIDI Program Select"), raw)


SLIDERS = {7: "Slider A", 8: "Slider B", 9: "Slider C", 10: "Slider D", 11: "Pedal 1", 12: "Pedal 2"}
FIXED = {1: "Mod wheel", 7: "Volume", 64: "Sustain pedal"}


def describe(m: bytes, glob: bytes | None = None) -> str:
    """One incoming message in words."""
    if m[0] >= 0xF0:
        return f"SysEx, {len(m)} bytes: {m[:12].hex(' ')}"
    kind, who = m[0] & 0xF0, f"Channel {(m[0] & 15) + 1}: "
    if kind in (0x80, 0x90):
        note = f"{c.NOTE[m[1] % 12]}{m[1] // 12 - 2}"
        return who + (f"Note {note} on, velocity {m[2]}" if kind == 0x90 and m[2] else f"Note {note} off")
    if kind == 0xB0 and m[1] == 0:
        return who + f"Bank {c.BANKS[m[2]] if m[2] < 5 else m[2]} chosen"
    if kind == 0xB0:
        slider = next((SLIDERS[i] for i in SLIDERS if glob and glob[i] == m[1]), None)
        return who + f"{slider or FIXED.get(m[1], f'Controller {m[1]}')} moved to {m[2]}"
    if kind == 0xC0:
        return who + f"Sound number {m[1]:03} chosen"
    if kind == 0xE0:
        return who + f"Pitch wheel at {(m[2] << 7 | m[1]) - 8192}"
    return who + f"Aftertouch {m[-1]}"
