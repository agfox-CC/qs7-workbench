"""Keeps the QS7 matching a project. One thread owns the MIDI port, everybody else only leaves it a note.

The next message always comes from comparing what the QS7 is believed to hold with the newest target, never from a list
of edits. So a fast drag cannot pile up, and coming back after trouble needs nothing special."""
from __future__ import annotations

import collections
import datetime
import enum
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, NamedTuple, Sequence

from . import codec as c
from .files import write_new
from .keyboard import QS7
from .link import Damaged, Link, LinkError, NoReply, RawLog
from .words import label

# seconds, seen on hardware on 2026-12-24
EDIT_GAP = 0.02                         # single edits this far apart all arrive
LOAD_GAP, MIX_LOAD_GAP = 0.3, 0.6       # what is sent to a part while its sound loads is lost
BYTE_TIME = 10 / 31250                  # one byte on a MIDI cable

QUIET = 0.35            # no change for this long, then read back
LOOK, RETRY = 1.0, 2.0  # how often to look for the adapter, and to try a QS7 or a port that did not answer
GLANCE = 10.0           # seconds between two looks at the mix, when nobody says how old it may be
HEAR_WITHIN = 2.0       # a note waits this long at most for its sound to load
TICK = 0.01
MOST_MIX_EDITS, MOST_PROGRAM_EDITS = 48, 24     # above this one dump is quicker
BACKUP_PARTS = 357
EFFECTS = 16            # stands beside the parts 0 to 15 in the list of what to read back

BANK, NUMBER = c.find_field("mix_channel", "Program", "Bank"), c.find_field("mix_channel", "Program", "Number")
ENABLE = c.find_field("mix_channel", "Level", "Enable")
SOUND_BITS, SOUND_AND_ON_BITS = 11, 12          # a part starts with number, bank and Enable
LETTERS = [{"bit": c.MIX_NAME_BIT + 7 * i, "bits": 7, "offset": 0, "max": 95, "func": 6, "page": i, "pot": 0} for i in range(10)]

NOT_ANSWERING = "The QS7 is not answering. Check that it is on and both MIDI cables are in."
IN_USE = "Another program is using the MIDI adapter. Close it, or the web page that uses MIDI."
PLUG_IN = "Plug in the MIDI adapter."
STOPPED = "The MIDI adapter stopped working. Unplug it and plug it back in."
OVERTAKEN = "Stopped, because the project changed meanwhile."
MISTAKE = "Something went wrong in this program. It is starting over with the QS7 by itself."
CLOSING = "The program is closing."
NOTHING_SENT = "The QS7 is ready. Nothing of a project is on it yet."
AS_IT_WAS = ("The QS7 is as it was before this program sent anything. "
             "If you were playing a single program, press PROGRAM on the QS7.")
HOLDS_ELSE = "The QS7 holds something else than the project now. Press Send it again to put the project back."
CHANGING = "The QS7 kept changing while it was read. Leave it alone for a moment and try again."


class Target(NamedTuple):
    """Everything a project puts in the QS7's temporary memory. None: an empty part, or effects left as they are."""
    mix: bytes
    programs: tuple[bytes | None, ...]
    effects: bytes | None


def as_held(target: Target) -> Target:
    """The target as the QS7 gives it back: without the bits of its sounds that hold nothing."""
    return target._replace(programs=tuple(p and c.heard(p) for p in target.programs))


class Status(enum.Enum):
    NO_ADAPTER = enum.auto()
    CONNECTING = enum.auto()
    SENDING = enum.auto()
    CHECKING = enum.auto()
    IN_SYNC = enum.auto()
    DIFFERS = enum.auto()
    NO_ANSWER = enum.auto()
    BUSY_PORT = enum.auto()
    IDLE = enum.auto()


@dataclass(frozen=True)
class Report:
    status: Status
    text: str = ""                      # one plain sentence with the next thing to do, "" when in sync
    mix_name: str = ""
    seen: Target | None = None          # as last read back from the QS7
    different: tuple[str, ...] = ()     # plain names of what differs
    simulated: bool = False
    progress: float | None = None
    stays: bool = False                 # what is on the QS7 stays there until he does something


class Before(NamedTuple):
    """What was in temporary memory before this program sent anything."""
    program: bytes      # Program mode
    effects: bytes
    mix: Target


class Edit(NamedTuple):
    message: bytes
    bit: int
    bits: int


class _Closing(Exception):
    pass


class _Trouble(Exception):
    """Something he can do something about."""

    def __init__(self, status: Status, text: str, pause: float):
        super().__init__(text)
        self.status, self.text, self.pause = status, text, pause


def _edits(have: bytes, want: bytes, start: int, size: int, fields, mode: int, sound=0, channel=0) -> list[Edit] | None:
    """The single edits that turn one into the other, or None if they cannot: a setting nobody has mapped, or a number
    above the legal top, which the QS7 would pull down."""
    differ, out = c.get(have, start, size) ^ c.get(want, start, size), []
    for f in fields if differ else ():
        mask = ((1 << f["bits"]) - 1) << f["bit"]
        if differ & mask:
            raw = c.get(want, start + f["bit"], f["bits"])
            if raw > f.get("max", raw):
                return None
            out.append(Edit(c.edit_field(mode, f, raw + min(f["offset"], 0), sound, channel), start + f["bit"], f["bits"]))
            differ &= ~mask
    return None if differ else out


def _all_or_none(groups) -> list[Edit] | None:
    out = []
    for edits in groups:
        if edits is None:
            return None
        out += edits
    return out


def mix_edits(have: bytes, want: bytes) -> list[Edit] | None:
    return _all_or_none([_edits(have, want, 0, 80, c.LAYOUT["mix_common"] + LETTERS, 1),
                         *(_edits(have, want, start, 64, c.LAYOUT["mix_channel"], 1, channel=ch)
                           for ch, start in enumerate(c.CHANNEL_BITS))])


def program_edits(have: bytes, want: bytes, part: int) -> list[Edit] | None:
    """None too when a drum kit is involved, its settings are not mapped."""
    drums = any(c.get(have, start, 680) != c.get(want, start, 680) and c.get(have, start, 1) | c.get(want, start, 1)
                for start in c.SOUND_BITS)
    if drums or c.get(have, 0, 80) != c.get(want, 0, 80):
        return None
    return _all_or_none(_edits(have, want, start, 680, c.LAYOUT["sound"], 2, i, part) for i, start in enumerate(c.SOUND_BITS))


def differences(want: Target, got: Target) -> tuple[str, ...]:
    """Plain names of what is not the same. Whatever is None on either side is left out."""
    out = []

    def fields(where: str, layer: int | None, table: str, a: bytes, b: bytes, start: int, skip=()) -> None:
        for f in c.LAYOUT[table]:
            if f not in skip and c.get(a, start + f["bit"], f["bits"]) != c.get(b, start + f["bit"], f["bits"]):
                out.append(f"{where} {label(layer, f['section'] + '/' + f['name'])}")

    if want.mix != got.mix:
        if c.get(want.mix, c.MIX_NAME_BIT, 70) != c.get(got.mix, c.MIX_NAME_BIT, 70):
            out.append("Name on the display")
        for i, start in enumerate(c.CHANNEL_BITS):
            if c.get(want.mix, start, SOUND_BITS) != c.get(got.mix, start, SOUND_BITS):
                out.append(f"Part {i + 1} sound")
            fields(f"Part {i + 1}", None, "mix_channel", want.mix, got.mix, start, (BANK, NUMBER))
        if not out:
            out.append("Settings of the whole mix")
    for i, (a, b) in enumerate(zip(want.programs, got.programs)):
        if a is None or b is None or a == b or f"Part {i + 1} sound" in out:
            continue
        found = len(out)
        if c.program_name(a) == c.program_name(b):
            for layer, start in enumerate(c.SOUND_BITS):
                if not c.get(a, start, 1) | c.get(b, start, 1):
                    fields(f"Part {i + 1}, Sound {layer + 1}", layer, "sound", a, b, start)
        if len(out) == found:
            out.append(f"Part {i + 1} sound")
    if None not in (want.effects, got.effects) and want.effects != got.effects:
        out.append("Effects")
    return tuple(out)


class _Watched:
    """The port, noting when bytes went by."""

    def __init__(self, port, now: Callable[[], float]):
        self.port, self.now = port, now
        self.heard = self.sent = 0.0

    def start(self, receive) -> None:
        def heard(message: bytes) -> None:
            self.heard = self.now()
            receive(message)

        self.port.start(heard)

    def send(self, message: bytes) -> None:
        self.port.send(message)
        self.sent = self.now()

    def close(self) -> None:
        self.port.close()


class Session:
    def __init__(self, open_port: Callable[[], object], present: Callable[[], bool], folder: Path,
                 on_report: Callable[[Report], None], simulated: bool = False, sleep=time.sleep, now=time.perf_counter):
        """`now` must tell milliseconds apart. On Windows time.monotonic moves in steps of 16, which cuts EDIT_GAP short."""
        self.open_port, self.present, self.folder, self.on_report = open_port, present, Path(folder), on_report
        self.simulated, self.sleep, self.now = simulated, sleep, now
        self.timeout = 0.7              # for one answer, asked for twice. The slowest seen took 0.16
        self._thread: threading.Thread | None = None

        # left here by any thread, picked up by the session's own
        self._lock = threading.Lock()   # only for swapping the target, never held while waiting
        self._target: Target | None = None
        self._wake, self._stop = threading.Event(), threading.Event()
        self._jobs: collections.deque[tuple[Callable, Callable]] = collections.deque()      # the work, and whom to tell
        self._music: collections.deque[tuple | None] = collections.deque()                  # play, or None for quiet
        self._check_asked = False
        self._shown = False             # show() was called, and nobody has looked yet whether the QS7 still holds that
        self._shows = 0                 # how often it was called

        # the session's own thread only
        self._port: _Watched | None = None
        self._link: Link | None = None
        self._qs7: QS7 | None = None
        self._activity = (0.0, 0.0)
        self._before: Before | None = None
        self._last: Report | None = None
        self._idle_text = NOTHING_SENT
        self._clear_at = self._looked = 0.0     # when the cable is free, when the adapter was last seen
        self._waiting: list[tuple] = []         # notes whose sound is still loading
        self._sounding: dict[tuple[int, int], float] = {}       # channel and note, and when it ends
        self._held: Target | None = None        # not to be sent, the QS7 was just read and holds something else
        self._glance_asked: tuple[float, float] | None = None   # when, and how old what was read may be
        self._read_at = 0.0
        self._settling: Target | None = None    # takes the place of the target, see settle()
        self._putting: tuple[Target | None, Callable] | None = None     # the target when putting back began, whom to tell
        self._copying = False                   # a backup is arriving, and nothing goes out until it is done
        self._in_mix = False                    # told to be in Mix mode since it last rested
        self._seen_mix: bytes | None = None
        self._seen_programs: list[bytes | None] = [None] * 16
        self._seen_effects: bytes | None = None
        self._stuck: set[str] = set()           # what the QS7 did not take even when everything was sent again
        self._forget()

    def _forget(self) -> None:
        """Nothing is known about the QS7's temporary memory, so all of it will be sent."""
        self._mix: bytes | None = None
        self._programs: list[bytes | None] = [None] * 16
        self._effects: bytes | None = None
        self._loaded = [0.0] * 16               # when each part has its sound and listens again
        self._unread = set(range(17))           # sent or never read, so to be read back
        self._checked: Target | None = None     # the target it was last compared with, if nothing was sent since
        self._resent = False
        self._most = 0                          # dumps to go when this round of sending began

    # for any thread, all return at once
    def start(self) -> None:
        if not self._thread:
            self._thread = threading.Thread(target=self._run, name="QS7 session", daemon=True)
            self._thread.start()

    def finish(self, seconds: float, sounds: bool = True) -> None:
        """Give what was asked for last this long to arrive and be read back. No waiting when the QS7 is not there, or when
        nothing is to go out: he has something else on it, it is being put back, a backup is being made, or nothing was sent
        to it yet. Without the sounds it only waits until the right parts are on, and that goes first."""
        end = time.monotonic() + seconds
        while self._link and self.on_its_way(sounds) and time.monotonic() < end:
            time.sleep(TICK)

    def on_its_way(self, sounds: bool = True) -> bool:
        """Is some of what was asked for last still to arrive, or to be read back?"""
        with self._lock:
            t = self._target
            if not self._before or self._putting or self._copying:
                return False
            if self._settling:
                return True
            return t is not None and t is not self._held and (self._shown or (t != self._checked if sounds else t.mix != self._mix))

    def close(self, timeout: float = 3.0) -> None:
        """Ends the notes and closes the port. Gives up waiting after `timeout`, the thread ends with the program."""
        self._stop.set()
        self._wake.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def show(self, target: Target) -> None:
        """Make the QS7 hold this, also over something else he has on it by now. The newest wins, and the same once more is new too."""
        new = self._sound(target)
        with self._lock:
            self._settling, self._target, self._shown, self._shows = None, new, True, self._shows + 1
        self._wake.set()

    def settle(self, target: Target) -> None:
        """This belongs on the QS7 from now on, but nobody asked for it to go there, as after saving. It takes the place of what was
        shown last. If he has something else on the QS7, that stays."""
        self._settling = self._sound(target)
        self._wake.set()

    @staticmethod
    def _sound(target: Target) -> Target:
        mix, programs, effects = target
        if (len(mix) != 138 or len(programs) != 16 or any(p is not None and len(p) != 350 for p in programs)
                or effects is not None and len(effects) != 65):
            raise ValueError("a target is 138 bytes of mix, 16 programs of 350 bytes or None, and 65 bytes of effects or None")
        return as_held(Target(mix, programs, effects))

    def check(self) -> None:
        """Read everything back now, and send it again if something differs."""
        self._check_asked = True
        self._wake.set()

    def glance(self, age: float = GLANCE) -> None:
        """See whether the QS7 still has the project, as soon as what was read last is this many seconds old.
        Sends nothing over it."""
        self._glance_asked = self.now(), age
        self._wake.set()

    def has_it(self, done: Callable[[bool], None]) -> None:
        """Look at the mix once more: is it still what was shown last?"""
        def look() -> tuple[bool, str]:
            t = self._target
            if t is not None and t is not self._held:
                self._glance(t)
            return t is not None and t is not self._held, ""
        self._ask_for(look, lambda yes, why: done(bool(yes)))

    def still_has_it(self, seconds: float) -> bool:
        """The same for whoever can wait. False when the QS7 is not there or does not say. What is still being sent needs no
        look, it goes over whatever is there. Only after a save that may not be so."""
        if not self._settling and self.on_its_way():
            return True
        answer, known = [False], threading.Event()
        self.has_it(lambda yes: (answer.__setitem__(0, yes), known.set()))
        end = time.monotonic() + seconds
        while self._link and not known.wait(TICK) and time.monotonic() < end:
            pass
        return answer[0]

    def play(self, channel: int, notes: Sequence[int], seconds: float, velocity: int = 96) -> None:
        """channel is 0 to 15, as parts are. A note waits for its own part's sound, not for the rest of the project."""
        if channel not in range(16):
            raise ValueError(f"no such channel: {channel}")
        self._music.append((channel, [n for n in notes if 0 <= n <= 127], seconds, max(1, min(127, velocity)), self.now()))

    def quiet(self) -> None:
        self._music.append(None)

    def fetch(self, done: Callable[[Target | None, str], None]) -> None:
        """What the QS7 holds now, in Mix mode, with None for parts that are off. Without an answer: None and why."""
        self._ask_for(self._fetch, done)

    def backup(self, path: Path, progress: Callable[[float], None], done: Callable[[Path | None, str], None]) -> None:
        """Save the User bank to a new file. `done` gets the file's path, or None and why not."""
        self._ask_for(lambda: self._back_up(Path(path), progress, done), done)

    def put_back(self, done: Callable[[Target | None, str], None]) -> None:
        """What was in temporary memory before this program sent anything. After it nothing is sent until the next show."""
        shows = self._shows                     # now, for what is shown from here on is newer, also when this has not begun yet
        self._ask_for(lambda: self._put_back(done, shows), done)

    def _ask_for(self, work: Callable, done: Callable) -> None:
        self._jobs.append((work, done))
        self._wake.set()

    @property
    def activity(self) -> tuple[float, float]:
        """When the last byte came in and went out, by self.now()."""
        port = self._port
        return (max(self._activity[0], port.heard), max(self._activity[1], port.sent)) if port else self._activity

    # the thread
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if not self._link:
                    self._connect()
                self._turn()
            except _Closing:
                break
            except Exception as e:
                self._recover(e)
        self._drop()
        self._refuse(CLOSING)

    def _turn(self) -> None:
        """One message, one question, or a short wait."""
        self._until(self._clear_at)
        self._wake.clear()
        if self._settling:
            self._settle(self._settling)
        if self._putting and self._target is not self._putting[0]:
            self._finish_putting(None, OVERTAKEN)
        t = self._before.mix if self._putting else self._target
        if self._shown and t is not None and not self._putting:
            if t == self._checked and self._other(t, self._read(self._qs7.read_mix)):
                self._forget()                  # he picked something else since, and what was shown goes over it
            with self._lock:
                self._shown = self._target is not t         # once more meanwhile
        if t is not None and t is not self._held and self._advance(t):
            return
        if self._jobs and not self._putting:
            self._do_job()
        elif t is None:
            if self._check_asked:
                self._check_asked = False
                self._look()
            if self._glance_asked:
                self._glance_asked, self._seen_mix = None, self._read(self._qs7.read_mix)
            self._report(Status.IDLE, self._idle_text)
            self._rest(LOOK)
        elif self._check_asked:
            self._held, self._stuck, self._resent = None, set(), False
            if not self._advance(t):
                self._mode("mix")
                self._check(t, everything=True)
        elif t is self._held or t == self._checked:
            if asked := self._glance_asked:
                if self._read_at >= asked[0]:
                    self._glance_asked = None
                elif self.now() - self._read_at > asked[1]:
                    self._glance_asked = None
                    if t is self._held:         # he was told already. Only its name may be another one by now.
                        self._seen_mix = self._read(self._qs7.read_mix)
                        self._report(self._last.status, self._last.text, self._last.different)
                    else:
                        self._glance(t)
            self._rest(LOOK)
        elif (due := self._clear_at + QUIET) > self.now():
            self._until(due, wakeable=True)
        else:
            self._check(t)

    def _until(self, moment: float, wakeable: bool = False) -> None:
        """Wait. Notes, the adapter and closing are looked after meanwhile."""
        self._breathe()
        while (left := moment - self.now()) > 0 and not (wakeable and self._wake.is_set()):
            self.sleep(min(max(left, 0.001), TICK))
            self._breathe()

    def _rest(self, seconds: float) -> None:
        self._in_mix = False                    # somebody may press PROGRAM meanwhile
        self._until(self.now() + seconds, wakeable=True)

    def _breathe(self) -> None:
        """What may happen between any two messages."""
        if self._stop.is_set():
            raise _Closing
        if self.now() - self._looked >= LOOK:
            self._looked = self.now()
            if not self._plugged_in():
                raise _Trouble(Status.NO_ADAPTER, PLUG_IN, LOOK)
        if self._before:
            self._play_notes()

    def _plugged_in(self) -> bool:
        try:
            return bool(self.present())
        except Exception as e:
            self._note_error(e)
            return False

    # connecting and trouble
    def _connect(self) -> None:
        if not self._plugged_in():
            raise _Trouble(Status.NO_ADAPTER, PLUG_IN, LOOK)
        self._looked = self.now()
        log, port = RawLog(self.folder / "logs" / "SIMULATED" if self.simulated else self.folder / "logs"), None
        try:
            port = _Watched(self.open_port(), self.now)
            self._link = Link(port, log)
            self._port = port
        except Exception as e:
            log.write("err", repr(e).encode("ascii", "replace"))
            log.close()
            if port:
                port.close()
            if not self._plugged_in():
                raise _Trouble(Status.NO_ADAPTER, PLUG_IN, LOOK) from e
            raise _Trouble(Status.BUSY_PORT, IN_USE, RETRY) from e
        self._qs7 = QS7(self._link, sleep=lambda seconds: self._until(self.now() + seconds))
        self._qs7.timeout = self.timeout
        self._clear_at = self.now()
        if not self._last or self._last.status is not Status.NO_ANSWER:     # that one stands until an answer comes
            self._report(Status.CONNECTING, "Looking for the QS7.")
        self._forget()
        self._idle_text = NOTHING_SENT
        if self._before:
            self._end_notes()       # also those whose end went to an adapter that was already out
            if self._held is not None and self._held is self._target:
                self._glance(self._held)    # he had something else on it, and has done nothing here since
            else:
                self._held, self._seen_mix = None, self._read(self._qs7.read_mix)
            if not self._held:
                self._mode("mix")
        else:
            self._keep_before()

    def _keep_before(self) -> None:
        """Read and save everything in temporary memory. Until that is on the disk nothing else is sent."""
        steps = iter(range(20))

        def step() -> None:
            self._report(Status.CONNECTING, "Keeping a copy of what is on the QS7 now.", progress=next(steps, 19) / 20)

        program = self._read_sound(0)
        step()
        effects = self._read_effects(0)
        step()
        self._mode("mix")
        mix = self._read_all(range(16), step)
        if not mix:
            raise _Trouble(Status.CONNECTING, CHANGING, RETRY)
        name = f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}.syx"
        path = self.folder / "backups" / "before" / (f"SIMULATED-{name}" if self.simulated else name)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_new(path, b"".join([
            c.dump(c.EDIT_PROGRAM, 0, program), c.dump(c.EDIT_EFFECTS, 0, effects), c.dump(c.MIX, c.MIX_EDIT_BUFFER, mix.mix),
            *(c.dump(c.EDIT_PROGRAM, i, p) for i, p in enumerate(mix.programs, 1)), c.dump(c.EDIT_EFFECTS, 1, mix.effects)]))
        self._before = Before(program, effects, mix)

    def _recover(self, e: Exception) -> None:
        """Say what is wrong, let go of the port, and wait a moment before connecting again."""
        status, text, pause = self._explain(e)
        self._drop()
        self._report(status, text)
        self._check_asked, until = False, self.now() + pause
        while self.now() < until and not self._stop.is_set() and not self._check_asked:
            self._refuse(text)
            self.sleep(TICK)

    def _explain(self, e: Exception) -> tuple[Status, str, float]:
        if isinstance(e, _Trouble):
            return e.status, e.text, e.pause
        self._note_error(e)
        if not self._plugged_in():
            return Status.NO_ADAPTER, PLUG_IN, LOOK
        if isinstance(e, NoReply):
            return Status.NO_ANSWER, str(e) if isinstance(e, Damaged) else NOT_ANSWERING, RETRY
        if isinstance(e, LinkError):
            return Status.NO_ADAPTER, STOPPED, LOOK
        if isinstance(e, OSError):
            return Status.CONNECTING, (f"What is on the QS7 now could not be saved in {self.folder} ({_plain(e)}). "
                                       "Nothing is sent until that works."), RETRY
        return Status.CONNECTING, MISTAKE, RETRY

    def _drop(self) -> None:
        """Close the port. Notes still sounding are ended, and again on coming back in case that got lost."""
        if not (link := self._link):
            return
        try:
            self.sleep(max(0.0, self._clear_at - self.now()))       # a long message may still be going out
            for channel, note in self._sounding:
                link.send(bytes([0x80 | channel, note, 0]))
        except Exception:
            pass        # that cable is gone
        self._activity = self.activity
        self._link = self._port = None
        try:
            link.close()
        except Exception:
            pass

    def _refuse(self, why: str) -> None:
        """Nothing can be asked or played now. Whoever waits is told why."""
        self._music.clear()
        self._waiting.clear()
        self._finish_putting(None, why)
        while self._jobs:
            self._tell(self._jobs.popleft()[1], None, why)

    # telling the window
    def _tell(self, callback: Callable, *what) -> None:
        try:
            callback(*what)
        except Exception as e:
            self._note_error(e)

    def _note_error(self, e: Exception) -> None:
        if self._link and self._link.log:
            text = " | ".join(line.strip() for line in traceback.format_exception(e))
            self._link.log.write("err", text.replace("\n", " | ").encode("ascii", "replace"))

    def _report(self, status: Status, text: str = "", different: tuple[str, ...] = (), progress: float | None = None) -> None:
        seen = Target(self._seen_mix, tuple(self._seen_programs), self._seen_effects) if self._seen_mix else None
        stays = self._target is None or self._target is self._held
        report = Report(status, text, c.mix_name(seen.mix) if seen else "", seen, different, self.simulated, progress, stays)
        if report != self._last and not self._stop.is_set():       # the window may be gone already
            self._last = report
            self._tell(self.on_report, report)

    # sending
    def _send(self, message: bytes, gap: float = EDIT_GAP) -> None:
        """One message, once the ones before it have had their time."""
        self._until(self._clear_at)
        started = self.now()
        self._link.send(message)
        self._clear_at = max(started + len(message) * BYTE_TIME, self.now()) + gap
        self._checked = None

    def _send_whole(self, message: bytes, gap: float = EDIT_GAP) -> None:
        """A dump. The QS7 takes it in Program mode too, but its keys would go on playing something else. Single edits
        are left alone: in Program mode they are lost, and reading back finds that out."""
        if not self._in_mix:
            self._mode("mix")
        self._send(message, gap)

    def _mode(self, kind: str) -> None:
        self._until(self._clear_at)
        self._qs7.select_mode(kind)
        self._in_mix = kind == "mix"

    def _advance(self, t: Target) -> bool:
        """Send the next message the QS7 needs, or wait for a sound to load. False if it should hold the target already."""
        if self._mix != t.mix:
            self._send_mix(t)
            return True
        dumps = []
        for i, want in enumerate(t.programs):
            have = self._programs[i]
            if want is None or want == have:
                continue
            edits = program_edits(have, want, i) if have else None
            if edits is None or len(edits) > MOST_PROGRAM_EDITS:
                dumps.append(i)
                continue
            self._report_sending(t)
            self._send(edits[0].message)
            self._programs[i] = c.put(have, *edits[0][1:], c.get(want, *edits[0][1:]))
            self._unread.add(i)
            return True
        effects = t.effects is not None and t.effects != self._effects
        if not dumps and not effects:
            return False
        self._report_sending(t)
        wanted = {play[0] for play in self._waiting}
        ready = [i for i in dumps if self._loaded[i] <= self.now()]
        if ready:
            i = min(ready, key=lambda i: (i not in wanted, i))
            self._send_whole(c.dump(c.EDIT_PROGRAM, i + 1, t.programs[i]))
            self._programs[i] = t.programs[i]
            self._unread.add(i)
        elif dumps:
            self._until(min(self._loaded[i] for i in dumps), wakeable=True)
        elif (loaded := max(self._loaded)) > self.now():        # loading a sound may bring its own effects
            self._until(loaded, wakeable=True)
        else:
            self._send_whole(c.dump(c.EDIT_EFFECTS, 1, t.effects))
            self._effects = t.effects
            self._unread.add(EFFECTS)
        return True

    def _send_mix(self, t: Target) -> None:
        want = t.mix
        edits = mix_edits(self._mix, want) if self._mix else None
        if edits is None or len(edits) > MOST_MIX_EDITS:
            self._mix, self._programs, self._effects = None, [None] * 16, None      # it loads all 16 parts again
            self._report_sending(t)
            self._send_whole(c.dump(c.MIX, c.MIX_EDIT_BUFFER, want), MIX_LOAD_GAP)
            self._mix = want
            return
        self._report_sending(t)
        for i, start in enumerate(c.CHANNEL_BITS):
            sound = c.get(want, start, SOUND_BITS)
            if c.get(self._mix, start, SOUND_BITS) != sound:
                for f in (BANK, NUMBER):
                    self._send(c.edit_field(1, f, c.get(want, start + f["bit"], f["bits"]), channel=i))
                self._mix = c.put(self._mix, start, SOUND_BITS, sound)
                self._programs[i] = self._effects = None
                self._loaded[i] = self._clear_at + LOAD_GAP
                return
        self._send(edits[0].message)
        self._mix = c.put(self._mix, *edits[0][1:], c.get(want, *edits[0][1:]))

    def _report_sending(self, t: Target) -> None:
        left = (self._mix is None) + sum(want is not None and have is None for want, have in zip(t.programs, self._programs))
        self._most = max(self._most, left)
        self._report(Status.SENDING, "Putting back what was on the QS7." if self._putting else "Sending to the QS7.",
                     progress=round(1 - left / self._most, 2) if self._most > 1 else None)

    # reading
    def _read(self, ask: Callable[..., bytes], *which) -> bytes:
        self._until(self._clear_at)
        answer = ask(*which)
        self._read_at = self.now()
        return answer

    def _read_sound(self, slot: int) -> bytes:
        return c.heard(self._read(self._qs7.read_program, slot))

    def _read_effects(self, number: int) -> bytes:
        """0 for Program mode, 1 for the mix."""
        return self._read(self._link.ask, c.sysex(c.ASK_EDIT_EFFECTS, number), c.EDIT_EFFECTS, number, self.timeout)

    def _check(self, t: Target, everything: bool = False) -> None:
        """Read back what was sent, or everything. A newer target ends it early, and what was not read stays on the list."""
        self._report(Status.CHECKING, "Reading it back from the QS7.")
        if everything:
            self._unread = set(range(17))
        mix, programs, effects = self._read(self._qs7.read_mix), [None] * 16, None
        self._seen_mix = mix
        for i, want in enumerate(t.programs):
            if want is not None and i in self._unread:
                if self._wake.is_set() and self._is_old(t):
                    return
                programs[i] = self._seen_programs[i] = self._read_sound(i + 1)
                if programs[i] == want:
                    self._unread.discard(i)
        if t.effects is not None and EFFECTS in self._unread:
            effects = self._seen_effects = self._read_effects(1)
            if effects == t.effects:
                self._unread.discard(EFFECTS)
        different = differences(t, Target(mix, tuple(programs), effects))
        if everything:
            self._check_asked = False
        if different and not self._resent and not set(different) <= self._stuck:
            self._mode("mix")       # somebody may have pressed PROGRAM, then all edits went nowhere
            self._forget()
            self._resent = True
            return
        self._checked, self._resent, self._most, self._stuck = t, False, 0, set(different)
        names = ", ".join(different[:3]) + (f" and {len(different) - 3} more" if len(different) > 3 else "")
        text = (f"Sent twice, but the QS7 still has something else for {names}. Press Send it again. "
                "If that does not help, turn the QS7 off and on first." if different else "")
        if different:           # believe what was read, so that the next edit puts it right
            self._mix = mix
            self._programs = [had if read is None else read for had, read in zip(self._programs, programs)]
            self._effects = self._effects if effects is None else effects
        if self._putting:
            self._finish_putting(None if different else t, text)
        else:
            self._held = t if different else None
            self._report(Status.DIFFERS if different else Status.IN_SYNC, text, different)

    def _glance(self, t: Target) -> None:
        """Whoever switches the QS7 off and on, or picks another mix on it, leaves another mix in it."""
        mix = self._seen_mix = self._read(self._qs7.read_mix)
        self._held = None                       # only now: without an answer it stays as it was
        if different := self._other(t, mix):
            self._forget()
            self._held = t                      # he may want what is there now, so nothing goes over it until he does something
            self._report(Status.DIFFERS, HOLDS_ELSE, different)

    @staticmethod
    def _other(t: Target, mix: bytes) -> tuple[str, ...]:
        """What this mix, just read, has different from the target's."""
        return differences(t, Target(mix, (None,) * 16, None))

    def _settle(self, new: Target) -> None:
        old = self._target
        his = (old not in (None, new) and old is not self._held and old == self._checked and not self._putting
               and self._other(old, self._read(self._qs7.read_mix)))
        if his:
            self._forget()                      # he picked something else on it since
        with self._lock:
            if not self._settling or self._target is not old:
                return                          # something was shown meanwhile, and that goes over whatever is there
            if his:
                self._held = old
            if self._settling is not new:
                return                          # settled once more. The next turn looks at it.
            self._settling = None
            if old in (None, new):
                return
            self._target = new
            if self._putting:
                self._putting = new, self._putting[1]
            stays = old is self._held
            self._held = new if stays else self._held
        if stays:
            self._glance(new)

    def _is_old(self, t: Target) -> bool:
        return self._target is not self._putting[0] if self._putting else self._target != t

    def _read_all(self, parts=None, step: Callable[[], None] = lambda: None) -> Target | None:
        """The mix with the sounds of these parts, or of those that are on. Again if somebody picks another mix on the QS7
        meanwhile, which would give one mix with the sounds of the other. None if that does not stop."""
        def sounds(mix: bytes) -> tuple:
            return c.get(mix, c.MIX_NAME_BIT, 70), *(c.get(mix, start, SOUND_BITS) for start in c.CHANNEL_BITS)

        mix = self._read(self._qs7.read_mix)
        for _ in range(3):
            programs: list[bytes | None] = [None] * 16
            for i, start in enumerate(c.CHANNEL_BITS):
                if i in parts if parts else c.get(mix, start + ENABLE["bit"], 1):
                    step()
                    programs[i] = self._read_sound(i + 1)
            step()
            effects = self._read_effects(1)
            before, mix = mix, self._read(self._qs7.read_mix)
            if sounds(before) == sounds(mix):
                self._mix = self._seen_mix = mix
                self._effects = self._seen_effects = effects
                for i, program in enumerate(programs):
                    if program is not None:
                        self._programs[i] = self._seen_programs[i] = program
                return Target(mix, tuple(programs), effects)

    def _look(self) -> Target | None:
        """What the QS7 holds in Mix mode, without parts that are off."""
        self._mode("mix")
        self._report(Status.CHECKING, "Reading what is on the QS7.")
        self._checked = None
        return self._read_all()

    # what was asked for
    def _do_job(self) -> None:
        work, done = self._jobs.popleft()
        try:
            answer = work()
        except _Closing:
            self._tell(done, None, CLOSING)
            raise
        except Exception as e:
            self._tell(done, None, self._explain(e)[1])
            raise
        if answer:
            self._tell(done, *answer)

    def _fetch(self) -> tuple[Target | None, str]:
        before, got, t = self._target, self._look(), self._target
        if not got:
            if t is not None:
                self._forget()          # and nothing goes out until he does something, he is busy at the QS7
                self._held = t
                self._report(Status.DIFFERS, CHANGING)
            return None, CHANGING
        if before is None or differences(before, got):
            if t is not None and (different := differences(t, got)):
                self._held = t      # sending it now would wipe out what was just read
                self._report(Status.DIFFERS, HOLDS_ELSE, different)
        elif t is self._held:
            self._held = None       # he put it right himself. What he changed here while it was read goes out as always.
        return got, ""

    def _back_up(self, path: Path, progress: Callable[[float], None], done: Callable) -> tuple[Path | None, str] | None:
        """QS7.backup cannot be stopped half way, so it gets a thread to wait in, and closing can leave it behind."""
        if self.simulated and not path.name.startswith("SIMULATED-"):
            path = path.with_name(f"SIMULATED-{path.name}")
        qs7, arrived, trouble = QS7(self._link), [0], []
        qs7.timeout = 2 * self.timeout

        def wait() -> None:
            try:
                qs7.backup(path, lambda n: arrived.__setitem__(0, n))
            except Exception as e:
                trouble.append(e)

        self._until(self._clear_at)
        t = self._target
        if t is not None and t is not self._held and t != self._checked:
            self._check(t)                      # or nobody can tell later whether he picked something else during the backup
            if t != self._checked:              # some of it got lost, as in Program mode, or he went on working. So that goes first.
                self._jobs.appendleft((lambda: self._back_up(path, progress, done), done))
                return None
        stood = self._last
        waiting, shown = threading.Thread(target=wait, daemon=True), -1
        self._copying = True
        waiting.start()
        try:
            while waiting.is_alive() or arrived[0] != shown:
                if arrived[0] != shown:
                    shown = arrived[0]
                    self._report(Status.CHECKING, "Making a backup.", progress=round(shown / BACKUP_PARTS, 2))
                    self._tell(progress, shown / BACKUP_PARTS)
                self._until(self.now() + TICK)
        finally:
            self._copying = False
        self._mode("mix")
        if t is None or t is self._held:
            self._forget()
            if t is not None and t is self._target:
                self._report(stood.status, stood.text, stood.different)      # it still is as he was told
        else:
            self._look_after_backup(t)
        if trouble:
            self._note_error(trouble[0])
            return None, _plain(trouble[0])
        return path, ""

    def _look_after_backup(self, t: Target) -> None:
        """What was on the QS7 is read and not sent again. That would cut off what he plays, and whoever closes the program
        in the middle of it is left with the stored sounds."""
        self._checked, self._unread = None, set(range(17))
        try:
            if t is self._target:
                self._glance(t)                 # he may have picked something else on the QS7 meanwhile
            elif self._other(t, self._read(self._qs7.read_mix)):
                self._forget()                  # he did, but changed something here too, so all of that goes out
        except LinkError:
            pass                                # the backup is made all the same, and the next question finds out what is wrong

    def _put_back(self, done: Callable, shows: int) -> tuple[None, str] | None:
        """Program mode here, the mix through the usual sending and checking, which then tells `done`."""
        def right() -> bool:
            return (self._read_sound(0), self._read_effects(0)) == self._before[:2]

        with self._lock:
            started, newer = self._target, self._shows != shows
        if newer:
            return None, OVERTAKEN
        if not right():
            self._mode("prog")
            self._send(c.dump(c.EDIT_PROGRAM, 0, self._before.program))
            self._send(c.dump(c.EDIT_EFFECTS, 0, self._before.effects))
            self._mode("mix")
            if not right():
                return None, "The QS7 did not take back the sound it had in Program mode."
        self._putting, self._check_asked, self._most = (started, done), True, 0
        return None

    def _finish_putting(self, held: Target | None, why: str) -> None:
        if not self._putting:
            return
        (started, done), self._putting = self._putting, None
        if held:
            with self._lock:
                if self._target is started:
                    self._target = None
            self._idle_text = AS_IT_WAS
        self._tell(done, held, why)

    # notes
    def _play_notes(self) -> None:
        now = self.now()
        while self._music:
            if play := self._music.popleft():
                self._waiting.append(play)
                continue
            self._waiting.clear()
            self._end_notes()
        for key, end in list(self._sounding.items()):
            if end <= now:
                self._note_off(*key)
                del self._sounding[key]
        for play in list(self._waiting):
            channel, notes, seconds, velocity, asked = play
            if now - asked < HEAR_WITHIN and self._loading(channel):
                continue
            self._waiting.remove(play)
            for note in notes:
                if (channel, note) in self._sounding:
                    self._note_off(channel, note)
                self._sounding[channel, note] = now + seconds
                self._link.send(bytes([0x90 | channel, note, velocity]))

    def _end_notes(self) -> None:
        for channel, note in self._sounding:
            self._note_off(channel, note)
        self._sounding.clear()
        for channel in range(16):
            self._link.send(bytes([0xB0 | channel, 123, 0]))        # All Notes Off

    def _note_off(self, channel: int, note: int) -> None:
        self._link.send(bytes([0x80 | channel, note, 0]))

    def _loading(self, part: int) -> bool:
        """Is this part still to get its sound, or to be turned on?"""
        t, start = self._target, c.CHANNEL_BITS[part]
        if t is None or t is self._held or self._putting or t.programs[part] is None:
            return False
        return (self._mix is None or self._programs[part] is None
                or c.get(self._mix, start, SOUND_AND_ON_BITS) != c.get(t.mix, start, SOUND_AND_ON_BITS))


def _plain(e: Exception) -> str:
    return e.strerror or str(e) if isinstance(e, OSError) else str(e)
