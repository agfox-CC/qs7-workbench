"""The first start with somebody's own QS7: finds the adapter and the MIDI channel, reads the 512 preset sounds out of it and makes
a backup of its User bank. The program comes without any of that, because the sounds belong to Alesis.

Only sound changes, questions and temporary memory: no sound or mix stored in the QS7 is written. One of its Global settings, MIDI
Program Select, is changed meanwhile. That and what was in temporary memory is put back at the end, also after a stop or an error.
What it was is in a file until then, for when the computer goes off half way. What has been read is kept, so the next try goes on
from there."""
from __future__ import annotations

import dataclasses
import datetime
import enum
import json
import os
import pathlib
import threading
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from . import codec as c
from .adapter import Ports, search
from .files import replace_text, write_new
from .keyboard import DUMP_GAP, EDIT_GAP, ON, QS7, SOON, Setup
from .library import factory_file, presets
from .link import Damaged, Link, LinkError, NoReply, RawLog, bare, find_port

SOUNDS, SIZE, EFFECTS = 512, c.DATA_SIZE[c.EDIT_PROGRAM], c.DATA_SIZE[c.EDIT_EFFECTS]
VOLUME = c.find_field("mix_channel", "Level", "Volume")
VOLUME_16 = c.CHANNEL_BITS[15] + VOLUME["bit"], VOLUME["bits"]
BACKUP_PARTS = 357
STRANGERS = 4           # so many sounds with other names than on the list, and it is another keyboard with other sounds
DETOUR = 50             # numbers away, to come at a sound from somewhere else
MIX_LOADS = 0.8         # a mix needs this long to load its sounds, and what is sent to it meanwhile is lost
PACE = 0.52             # seconds for one sound, until it is known how long they take here


class Step(enum.Enum):
    """What is going on, and about how many seconds it takes."""
    LOOKING = "Looking for the QS7", 2
    KEEPING = "Keeping a copy of what is on it now", 6
    CHANNEL = "Finding its MIDI channel", 10
    SOUNDS = "Reading its sounds", PACE * SOUNDS
    RETURNING = "Putting the QS7 back as it was", 8
    BACKUP = "Making a backup of its User bank", 30

    def __init__(self, text: str, seconds: float):
        self.text, self.seconds = text, seconds


class What(enum.Enum):
    """What can be wrong: in one sentence, and then what to try, one thing after the other. {} is who is, see _are(), or a reason."""
    NO_ADAPTER = (
        "No MIDI adapter is plugged in.",
        "Plug the USB MIDI adapter into the computer. That is the cable or the small box between USB and the two round MIDI plugs.",
        "Try another USB socket, on the computer itself and not on a hub.",
        "Some adapters need a driver. Get it from the website of the maker, install it and restart the computer.")
    BUSY = (
        "Another program has the MIDI adapter.",
        "{} taken. Close the other program: a music program, another editor for the QS7, or a web page that uses MIDI.",
        "Unplug the adapter, wait five seconds and plug it in again.",
        "Restart the computer, and open nothing else before this program.")
    SILENT = (
        "The QS7 is not answering.",
        "Is the QS7 switched on, and are both cables in? One belongs in its MIDI IN and one in its MIDI OUT, none in MIDI THRU.",
        "Put the two plugs in the other way round. The plug marked OUT on many adapters belongs in MIDI IN on the QS7.",
        "{} taken by another program. If the QS7 is connected there, close that program.",
        "Look into the Global settings of the QS7. I/O has to be MIDI, and MIDI Out has to be Out.",
        "Try another adapter. Some cheap ones cannot carry the long messages the QS7 sends.")
    DAMAGED = (
        "The answers of the QS7 arrive damaged.",
        "Push the MIDI plugs in firmly, at both ends.",
        "Plug the adapter into the computer itself and not into a hub.",
        "Try another adapter. Some cheap ones lose parts of the long messages the QS7 sends.")
    GENERAL_MIDI = (
        "General MIDI is switched on in the QS7.",
        "As long as it is on, the QS7 does not go to its other sounds. Press GLOBAL on the QS7, go along with the PAGE buttons until "
        "the display says General MIDI, and switch it off. Then press Try again.")
    DEAF = (
        "The QS7 does not change its sound.",
        "Do not touch the buttons of the QS7 while it is being read.",
        "Press PROGRAM on the QS7, so that it plays a single sound.",
        "Switch the QS7 off and on again.")
    QUIET = (
        "The QS7 has stopped answering.",
        "Is it still switched on, and are both MIDI cables still in?",
        "Switch the QS7 off and on again.",
        "Unplug the adapter, wait five seconds and plug it in again.")
    UNPLUGGED = (
        "The MIDI adapter is no longer there.",
        "Plug it into the computer again.",
        "Try another USB socket, on the computer itself and not on a hub.")
    DISK = (
        "The program cannot save in its folder.",
        "The computer says: {}. Make sure there is room on the disk.",
        "Move the whole folder of this program into your Documents and start it from there. Some folders are locked.")
    BACKUP = (
        "The backup did not arrive whole.",
        "Leave the QS7 alone for the half minute it needs for the backup.",
        "Push the MIDI plugs in firmly, and plug the adapter into the computer itself and not into a hub.")
    MISTAKE = (
        "Something went wrong in this program.",
        "Try again. Nothing that has been read is lost.",
        "Close the program and start it again. What happened is in the file workbench-errors.txt in its folder logs.")


@dataclass(frozen=True)
class Progress:
    step: Step
    done: float             # 0 to 1, of all the steps
    seconds: float          # left, about
    count: int              # sounds that have been read
    bank: int = 0           # the last of them, once there is one
    number: int = 0
    name: str = ""


class Stopped(Exception):
    """Somebody pressed Stop. note: something he should know, or empty."""
    note = ""


class Trouble(Exception):
    """title and checks are fit to be shown. note: something else he should know, or empty."""

    def __init__(self, what: What, detail: str = ""):
        self.what, self.note = what, ""
        self.title = what.value[0]
        self.checks = tuple(check.replace("{}", detail) for check in what.value[1:] if detail or "{}" not in check)
        super().__init__(" ".join((self.title, *self.checks)))


def _are(names: Sequence[str]) -> str:
    """"A is", "A and B are", "A, B and C are"."""
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names) + (" are" if names[1:] else " is") if names else ""


@dataclass(frozen=True)
class _Before:
    """What was in temporary memory before anything was sent, and which way it was playing. The first two are known before anything is
    changed, the kind before the mode is, and the rest before a sound is."""
    select: int                         # MIDI Program Select
    mix: bytes
    kind: str = ""                      # "prog" or "mix"
    program: bytes = b""
    effects: bytes = b""
    programs: tuple[bytes, ...] = ()    # all 16 parts, also those that are off
    mix_effects: bytes = b""

    @property
    def whole(self) -> bool:
        return bool(self.mix_effects)

    def text(self) -> str:
        return json.dumps({"about": "What was on the QS7 when the first start was cut off. The next one puts it back.",
                           **{name: value.hex() if isinstance(value, bytes) else [p.hex() for p in value] if name == "programs" else value
                              for name, value in dataclasses.asdict(self).items()}}, indent=1)

    @classmethod
    def read(cls, path: pathlib.Path) -> "_Before | None":
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
            mix, program, effects, mix_effects = (bytes.fromhex(found[name]) for name in ("mix", "program", "effects", "mix_effects"))
            was = cls(found["select"], mix, found["kind"], program, effects, tuple(map(bytes.fromhex, found["programs"])), mix_effects)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None
        if len(mix) != c.DATA_SIZE[c.MIX] or was.select not in range(18) or was.kind not in ("prog", "mix") and (was.whole or was.kind):
            return None
        sizes = [len(data) for data in (program, effects, *was.programs, mix_effects)]
        return was if sizes == ([SIZE, EFFECTS, *[SIZE] * 16, EFFECTS] if was.whole else [0] * 3) else None


class _Reader(QS7):
    """The engine, with two things a stranger's keyboard needs."""
    program = bytes(SIZE)           # the last one that was read

    def read_program(self, slot: int = 0) -> bytes:
        self.program = super().read_program(slot)
        return self.program

    def _find_setup(self, say) -> Setup | None:
        return super()._find_setup(say) or self._find_by_moving(say)

    def _find_by_moving(self, say) -> Setup | None:
        """When its sounds have other names than on our list: which channel makes it go from one to the other?"""
        for select in dict.fromkeys((ON, self.read_global()[13])):
            self.setup = dataclasses.replace(self.setup, program_select=select, mix_select=None)
            self.prepare("prog")
            here = self.load("prog", 1, 20, None, everywhere=True)
            there = self.load("prog", 1, 40, None, everywhere=True)
            if here == there or self.load("prog", 1, 20, None, everywhere=True) != here:
                continue
            for channel in range(1, 17):
                self.setup = dataclasses.replace(self.setup, channel=channel)
                if self.load("prog", 1, 40, there) == there and self.load("prog", 1, 20, here) == here:
                    say(f"Programs switch on channel {channel}")
                    self.setup.mix_select = self._find_mix_select(say)
                    return self.setup
        return None


def _same_twice(read: Callable[[], bytes], first: bytes | None = None) -> bytes:
    """Read until two in a row are the same. The QS7's messages have no checksum, and some adapters spoil a byte now and then."""
    data = first or read()
    for _ in range(5):
        before, data = data, read()
        if data == before:
            return data
    raise Damaged("The QS7 is answering, but its messages arrive damaged.")


class FirstTime:
    """run() does everything and comes back when it is done. It belongs in a thread of its own. After Stopped or Trouble it can be
    called again, and goes on. home: the folder of the program."""

    def __init__(self, home, ports: Ports | None = None, sleep=time.sleep, now=time.monotonic, wait: float = SOON):
        self.home, self.ports, self.sleep, self.now, self.wait = pathlib.Path(home), ports or Ports(), sleep, now, wait
        self.timeout, self.backup_timeout = 0.7, 1.5
        self._part = factory_file(self.home).with_suffix(".part")       # what has been read so far, the first sounds first
        self._say: Callable[[Progress], None] = lambda progress: None
        self._stop, self._may_stop = threading.Event(), True
        self._note_file = self.home / "backups" / "before" / "put-back.json"
        self._before = _Before.read(self._note_file)    # stays until it is back on the QS7, over more than one try if need be
        self._adapter: tuple[str, str] | None = None
        self._strangers = 0
        self._last: tuple[int, int, str] = 0, 0, ""
        self._began: tuple[float, int] | None = None
        self._done = 0.0
        self._look_what_is_kept()
        self._steps = self._to_do()

    def _look_what_is_kept(self) -> None:
        self._complete = False
        try:
            self._kept = self._part.read_bytes()
        except OSError:
            self._kept = b""

    # for whoever shows it
    @property
    def count(self) -> int:
        """How many sounds have been read, now or an earlier time."""
        return SOUNDS if self.complete else min(len(self._kept) // SIZE, SOUNDS)

    @property
    def complete(self) -> bool:
        """All the sounds are there. Only the backup may still be missing."""
        self._complete = self._complete or bool(presets(self.home))
        return self._complete

    @property
    def damaged(self) -> bool:
        """There is a file with the sounds, but it is no good."""
        return not self.complete and factory_file(self.home).exists()

    @property
    def cut_off(self) -> bool:
        """The QS7 is not as it was yet. At the start of the program: it was cut off an earlier time."""
        return bool(self._before)

    @property
    def seconds(self) -> float:
        """About how long everything takes that is still to do."""
        return sum((SOUNDS - self.count) * PACE if step is Step.SOUNDS else step.seconds for step in self._to_do())

    def stop(self) -> None:
        """From any thread. run() puts the QS7 back as it was and then raises Stopped."""
        self._stop.set()

    def clear_stop(self) -> None:
        self._stop.clear()

    def run(self, say: Callable[[Progress], None] = lambda progress: None) -> None:
        self._say, self._may_stop, self._began, self._done = say, True, None, 0.0
        self._look_what_is_kept()
        self._steps = self._to_do()
        try:
            self._check()
            self._run()
        except (Stopped, Trouble) as e:
            e.note = self._note()
            raise
        except Exception as e:
            trouble = self._explain(e)
            trouble.note = self._note()
            raise trouble from e
        finally:
            self.clear_stop()

    def _to_do(self) -> list[Step]:
        return [Step.LOOKING, *[Step.RETURNING] * self.cut_off, Step.BACKUP] if self.complete else list(Step)

    # the whole thing
    def _run(self) -> None:
        self._report(Step.LOOKING)
        logs = self.home / "logs"
        heard = search(self.ports, self._adapter, self.wait, RawLog(logs))
        self._check()
        if not heard.adapter:
            taken = _are(heard.busy)
            raise (Trouble(What.NO_ADAPTER) if not heard.there else Trouble(What.DAMAGED) if heard.damaged
                   else Trouble(What.BUSY, taken) if set(heard.busy) == set(heard.there) else Trouble(What.SILENT, taken))
        self._adapter = heard.adapter
        link = Link(self._open(heard.adapter), RawLog(logs))
        try:
            qs7 = _Reader(link, Setup(adapter=heard.adapter), self._wait)
            qs7.timeout = self.timeout
            if qs7.read_global()[17]:
                raise Trouble(What.GENERAL_MIDI)
            if self._before or not self.complete:
                self._read(qs7)
            self._may_stop = True
            self._check()
            self._back_up(qs7)
        finally:
            link.close()

    def _open(self, adapter: tuple[str, str]):
        for _ in range(4):
            try:
                return self.ports.open(adapter)
            except LinkError:           # the search has only just let go of it
                self._wait(0.3)
        raise Trouble(What.BUSY, _are([bare(adapter[1])]))

    def _read(self, qs7: _Reader) -> None:
        """The channel and the sounds. However that ends, the QS7 is put back."""
        found = None
        try:
            if self._before and not self._before.whole:
                self._undo_the_test(qs7)
            if not self._before and not self.complete:
                self._keep(qs7)
            if not self.complete:
                self._report(Step.CHANNEL)
                found = qs7.find_setup()
                if not found:
                    raise Trouble(What.DEAF)
                found.save(self.home / "config.json")
                self._sounds(qs7)
        finally:
            if self._before:
                self._may_stop = False
                if self._before.whole:
                    self._put_back(qs7, found)
                else:
                    self._undo_the_test(qs7)

    # temporary memory, before and after
    def _remember(self, before: _Before | None) -> None:
        """Also on the disk, before anything of it is changed. None: the QS7 is as it was."""
        self._before = before
        if before:
            replace_text(self._note_file, before.text())
        else:
            for path in (self._note_file, self._note_file.with_name(self._note_file.name + ".bak")):
                path.unlink(missing_ok=True)

    def _keep(self, qs7: _Reader) -> None:
        """Read everything in temporary memory and save it. Until that is on the disk no sound is changed."""
        parts = iter(range(1, 20))

        def step() -> None:
            self._report(Step.KEEPING, next(parts) / 20)
            self._check()
        self._report(Step.KEEPING)
        select = _same_twice(qs7.read_global)[13]
        program = _same_twice(qs7.read_program)
        effects = self._effects(qs7, 0)
        step()
        mix = _same_twice(qs7.read_mix)
        self._remember(_Before(select, mix))
        kind = self._playing(qs7, mix)
        self._remember(_Before(select, mix, kind))
        qs7.select_mode("mix")
        programs = []
        for slot in range(1, 17):
            programs.append(_same_twice(lambda: qs7.read_program(slot)))
            step()
        mix_effects = self._effects(qs7, 1)
        if _same_twice(qs7.read_mix) != mix:
            raise Trouble(What.DEAF)            # somebody is at the buttons
        write_new(self._new_file("before", ""), b"".join([
            c.dump(c.EDIT_PROGRAM, 0, program), c.dump(c.EDIT_EFFECTS, 0, effects), c.dump(c.MIX, c.MIX_EDIT_BUFFER, mix),
            *(c.dump(c.EDIT_PROGRAM, i, p) for i, p in enumerate(programs, 1)), c.dump(c.EDIT_EFFECTS, 1, mix_effects)]))
        self._remember(_Before(select, mix, kind, program, effects, tuple(programs), mix_effects))

    @staticmethod
    def _effects(qs7: _Reader, which: int) -> bytes:
        return _same_twice(lambda: qs7._ask(c.sysex(c.ASK_EDIT_EFFECTS, which), c.EDIT_EFFECTS, which))

    def _playing(self, qs7: _Reader, mix: bytes) -> str:
        """The QS7 cannot be asked whether it is playing a program or a mix. But only with a mix does it take a change to the mix, so
        part 16 gets another volume for a moment. A change that got lost on the way looks like a program, so it is tried three times."""
        was = c.get(mix, *VOLUME_16)
        for _ in range(3):
            qs7.link.send(c.edit_field(1, VOLUME, was - 1 if was else 1, channel=15))
            self._wait(EDIT_GAP)
            if _same_twice(qs7.read_mix) != mix:
                self._volume_back(qs7)
                return "mix"
        return "prog"

    def _tested(self, mix: bytes) -> bool:
        """Is that the mix from before with part 16 at another volume? If more is different he has picked something else since."""
        was = self._before.mix
        return mix != was == c.put(mix, *VOLUME_16, c.get(was, *VOLUME_16))

    def _volume_back(self, qs7: _Reader) -> None:
        for _ in range(4):
            if not self._tested(_same_twice(qs7.read_mix)):
                return
            qs7.link.send(c.edit_field(1, VOLUME, c.get(self._before.mix, *VOLUME_16), channel=15))
            self.sleep(EDIT_GAP)
        raise LinkError("The QS7 did not take back what was on it.")

    def _undo_the_test(self, qs7: _Reader) -> None:
        """When that is as far as it came. Only the volume of part 16 and the mode can be different then."""
        now = _same_twice(qs7.read_mix)
        if self._tested(now):
            qs7.select_mode("mix")              # it was on one, or the volume would not have changed
            self._volume_back(qs7)
        elif now == self._before.mix and self._before.kind == "prog":
            qs7.select_mode("prog")
            qs7.read_mix()                      # is it still there?
        self._remember(None)

    def _put_back(self, qs7: _Reader, found: Setup | None) -> None:
        """Send what is not as it was and look again, until nothing is left to send."""
        was = self._before
        self._report(Step.RETURNING)
        self._pick_again(qs7, found)
        for part in range(4):
            sent = False

            def put(read: Callable[[], bytes], op: int, number: int, data: bytes, pause: float = DUMP_GAP) -> None:
                nonlocal sent
                same = (lambda there: c.heard(there) == c.heard(data)) if op == c.EDIT_PROGRAM else data.__eq__
                if not (same(read()) or same(read())):          # a second look, if the first arrived with a wrong byte in it
                    qs7.link.send(c.dump(op, number, data))
                    self.sleep(pause)
                    sent = True

            qs7.select_mode("prog")
            put(qs7.read_program, c.EDIT_PROGRAM, 0, was.program)
            put(lambda: self._effects(qs7, 0), c.EDIT_EFFECTS, 0, was.effects)
            qs7.select_mode("mix")
            put(qs7.read_mix, c.MIX, c.MIX_EDIT_BUFFER, was.mix, MIX_LOADS)
            for slot, program in enumerate(was.programs, 1):
                put(lambda: qs7.read_program(slot), c.EDIT_PROGRAM, slot, program)
            put(lambda: self._effects(qs7, 1), c.EDIT_EFFECTS, 1, was.mix_effects)
            if qs7.read_global()[13] != was.select:
                qs7.set_global("MIDI Program Select", was.select)
            self._report(Step.RETURNING, (part + 1) / 4)
            if not sent:
                qs7.select_mode(was.kind)
                qs7.read_mix()                                  # is it still there?
                self._remember(None)
                return
        raise LinkError("The QS7 did not take back what was on it.")

    def _pick_again(self, qs7: _Reader, found: Setup | None) -> None:
        """The program it was on, so that its number is in the display again too. A dump brings back only the sound."""
        name = c.program_name(self._before.program)
        at = next(((b, c.FACTORY[bank].index(name)) for b, bank in enumerate(c.BANKS) if name in c.FACTORY[bank]), None)
        for i in range(0, len(self._kept), SIZE):
            if c.heard(self._kept[i:i + SIZE]) == c.heard(self._before.program):
                at = i // SIZE // 128 + 1, i // SIZE % 128
        if found and at and c.heard(qs7.read_program()) != c.heard(self._before.program):
            qs7.setup = found
            qs7.prepare("prog")
            qs7.load("prog", *at, name)

    def _note(self) -> str:
        if not self._before:
            return ""
        select = c.shown_global(c.global_field("MIDI Program Select"), self._before.select)
        by_hand = f" and set MIDI Program Select in its Global settings to {select}" * (self._before.whole and self._before.select != ON)
        return ("The QS7 could not be put back as it was. No sound or mix stored in it was changed. It is put back when you go on, or you "
                f"pick your sound on it again yourself{by_hand}.")

    # the sounds
    def _sounds(self, qs7: _Reader) -> None:
        self._part.parent.mkdir(parents=True, exist_ok=True)
        qs7.prepare("prog")
        qs7.read_program()
        self._strangers = 0
        self._check_kept(qs7)
        with self._part.open("ab") as part:
            part.truncate(len(self._kept))
            self._began = self.now(), self.count
            self._report(Step.SOUNDS, self.count / SOUNDS)
            for i in range(self.count, SOUNDS):
                data = self._sure(qs7, i)
                part.write(data)
                part.flush()
                os.fsync(part.fileno())
                self._kept += data
                self._last = i // 128 + 1, i % 128, c.program_name(data)
                self._report(Step.SOUNDS, self.count / SOUNDS)
        path = factory_file(self.home)
        for n in range(1, 100):
            if not path.exists():
                break
            aside = path.with_suffix(f".damaged{n if n > 1 else ''}.bin")       # or it would not be read again
            if not aside.exists():
                path.rename(aside)
        write_new(path, self._kept)
        self._complete = True
        self._part.unlink()

    def _check_kept(self, qs7: _Reader) -> None:
        """The last sound of an earlier time is read again: it may be cut off, or that was another QS7."""
        self._kept = self._kept[:min(len(self._kept) // SIZE, SOUNDS) * SIZE]
        for _ in range(2):
            if not self._kept or c.heard(self._sure(qs7, self.count - 1)) == c.heard(self._kept[-SIZE:]):
                return
            self._kept = self._kept[:-SIZE]
        self._kept = b""

    def _sure(self, qs7: _Reader, i: int) -> bytes:
        """This sound, and certainly this one. The name on the list proves it if the sound before had another. Any other name counts
        if the same sound comes again after a detour over a different one."""
        bank, n = i // 128 + 1, i % 128
        want = qs7.expected_name("prog", bank, n)
        for _ in range(3):
            before = c.program_name(qs7.program)
            data = self._load(qs7, bank, n, want if self._strangers < STRANGERS else None)
            name = c.program_name(data)
            if name != before and (name == want or self._strangers >= STRANGERS):
                return data
            other = self._load(qs7, bank, (n + DETOUR) % 128, None)
            again = self._load(qs7, bank, n, None)
            if c.program_name(again) == want != c.program_name(other):
                return again
            if c.heard(data) == c.heard(again) != c.heard(other):
                self._strangers += 1
                return again
            qs7.prepare("prog")         # somebody may have pressed a button on the QS7
        raise Trouble(What.DEAF)

    @staticmethod
    def _load(qs7: _Reader, bank: int, n: int, want: str | None) -> bytes:
        qs7.load("prog", bank, n, want)
        return _same_twice(qs7.read_program, qs7.program)

    # the User bank
    def _back_up(self, qs7: _Reader) -> None:
        """QS7.backup cannot be stopped half way, so it gets a thread to wait in, which Stop leaves behind."""
        path, arrived, failed = self._new_file("", "QS7-backup-"), [0], []
        qs7.timeout = self.backup_timeout

        def wait() -> None:
            try:
                qs7.backup(path, lambda n: arrived.__setitem__(0, n))
            except Exception as e:
                failed.append(e)

        self._report(Step.BACKUP)
        self._check()
        waiting, shown = threading.Thread(target=wait, daemon=True), 0
        waiting.start()
        while waiting.is_alive():
            self._check()
            waiting.join(0.05)
            if arrived[0] != shown:
                shown = arrived[0]
                self._report(Step.BACKUP, shown / BACKUP_PARTS)
        if failed and isinstance(failed[0], LinkError) and arrived[0] and not self._gone():
            raise Trouble(What.BACKUP) from failed[0]
        if failed:
            raise failed[0]
        self._report(Step.BACKUP, 1.0)

    def _new_file(self, folder: str, name: str) -> pathlib.Path:
        """In backups, called after the time. Two tries can come within one second."""
        when = datetime.datetime.now()
        while (path := self.home / "backups" / folder / f"{name}{when:%Y-%m-%d-%H%M%S}.syx").exists():
            when += datetime.timedelta(seconds=1)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    # what is said about it
    def _explain(self, e: Exception) -> Trouble:
        if isinstance(e, OSError):
            return Trouble(What.DISK, (e.strerror or str(e)).rstrip("."))
        if not isinstance(e, LinkError):
            return Trouble(What.MISTAKE)
        return Trouble(What.UNPLUGGED if self._gone() else What.DAMAGED if isinstance(e, Damaged)
                       else What.QUIET if isinstance(e, NoReply) else What.DEAF)

    def _gone(self) -> bool:
        """Is the adapter still plugged in?"""
        try:
            return None in [find_port(name, names) for name, names in zip(self._adapter, self.ports.names())]
        except Exception:
            return True

    def _report(self, step: Step, part: float = 0.0) -> None:
        if step is Step.RETURNING and not self.complete:        # the rest is not done now
            self._say(Progress(step, self._done, (1 - part) * step.seconds, self.count, *self._last))
            return
        at = self._steps.index(step)
        done = (sum(s.seconds for s in self._steps[:at]) + part * step.seconds) / sum(s.seconds for s in self._steps)
        to_read = (SOUNDS - self.count) * self._pace()
        left = to_read if step is Step.SOUNDS else (1 - part) * step.seconds
        left += sum(to_read if s is Step.SOUNDS else s.seconds for s in self._steps[at + 1:])
        self._done = done
        self._say(Progress(step, done, left, self.count, *self._last))

    def _pace(self) -> float:
        """Seconds for one sound here. The first ones do not say much yet."""
        if not self._began:
            return PACE
        began, at = self._began
        return (10 * PACE + self.now() - began) / (10 + self.count - at)

    def _wait(self, seconds: float) -> None:
        self._check()
        self.sleep(seconds)

    def _check(self) -> None:
        """Raises only once, so that what is done after a stop is not stopped itself."""
        if self._stop.is_set() and self._may_stop:
            self._may_stop = False
            raise Stopped
