"""Everything between the program and the MIDI cable: ports, the safety lock, matching replies, the raw log."""
from __future__ import annotations

import datetime
import pathlib
import re
import threading

from . import codec as c

# Requests, edit buffers and single edits. Anything else that is SysEx is refused, including commands we do not know.
READS = {c.ASK_USER_PROGRAM: 8, c.ASK_EDIT_PROGRAM: 8, c.ASK_USER_EFFECTS: 8, c.ASK_EDIT_EFFECTS: 8,
         c.ASK_GLOBAL: 7, c.ASK_ALL: 7, c.SELECT_MODE: 8, c.ASK_MIX: 8, c.EDIT: 11}
# Where a single edit may go: the settings on our list and the ten letters of a mix's name. The QS7 keeps its Global settings when it is
# switched off, so of those only the two it needs to go to a sound go out, unless the caller says that another one is meant.
EDITS = {(mode, f["func"], f["page"], f["pot"]) for mode, table in ((0, "global"), (1, "mix_common"), (1, "mix_channel"), (2, "sound"))
         for f in c.LAYOUT[table]} | {(1, 6, letter, 0) for letter in range(10)}
OUR_GLOBALS = {(0, f["func"], f["page"], f["pot"]) for f in (c.global_field("MIDI Program Select"), c.global_field("Master Pitch"))}
CHANNEL_SIZE = {0x80: 3, 0x90: 3, 0xA0: 3, 0xB0: 3, 0xC0: 2, 0xD0: 2, 0xE0: 3}


class LinkError(Exception):
    """The MIDI connection is not usable. The text is fit to show the player."""


class NoReply(LinkError):
    pass


class Damaged(NoReply):
    """Replies come, but broken."""


class StoreRefused(Exception):
    """The message would change the QS7's stored memory, or is not known to be safe."""


def check_safe(message: bytes, allow_global: bool = False) -> None:
    """Raise unless the message is one complete message that cannot write stored sounds and mixes, nor a Global setting the program has
    no business with."""
    m = bytes(message)
    if not m or m[0] < 0x80:
        raise StoreRefused(f"not a complete MIDI message: {m.hex(' ')}")
    if m[0] != 0xF0:
        size = CHANNEL_SIZE.get(m[0] & 0xF0)
        if size != len(m) or any(b > 0x7F for b in m[1:]):
            raise StoreRefused(f"not one complete channel message: {m.hex(' ')}")
        return
    if not c.is_qs7(m) or any(b > 0x7F for b in m[1:-1]):
        raise StoreRefused(f"not one complete QS7 message: {m[:12].hex(' ')}")
    op, size = m[5], len(m)
    if op == c.EDIT and size == READS[op]:
        to = m[6] >> 5, m[6] & 31, m[7] & 31, m[8] >> 1 & 3
        if to in EDITS and (to[0] or allow_global or to in OUR_GLOBALS):
            return
        raise StoreRefused(f"an edit of {'a Global setting' if to in EDITS else 'a setting that is not on our list'}: {m.hex(' ')}")
    if READS.get(op) == size:
        return
    if op == c.EDIT_PROGRAM and size == c.MESSAGE_SIZE[op] and m[6] <= 16:
        return
    if op == c.EDIT_EFFECTS and size == c.MESSAGE_SIZE[op] and m[6] <= 1:
        return
    if op == c.MIX and size == c.MESSAGE_SIZE[op] and m[6] == c.MIX_EDIT_BUFFER:
        return
    raise StoreRefused(f"command {op:02X} ({size} bytes) can change the QS7's stored memory, or is not known to be safe")


class RawLog:
    """Every byte in and out, one file a day."""

    def __init__(self, folder: pathlib.Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"midi-{datetime.date.today():%Y-%m-%d}.txt"
        self._file = self.path.open("a", encoding="ascii", buffering=1)
        self._lock = threading.Lock()
        self.failed = False

    def write(self, direction: str, message: bytes) -> None:
        with self._lock:
            if self.failed or self._file.closed:
                return
            try:
                self._file.write(f"{datetime.datetime.now():%H:%M:%S.%f} {direction} {bytes(message).hex(' ')}\n")
            except OSError:         # a full disk must not stop the sound changes
                self.failed = True

    def close(self) -> None:
        with self._lock:
            try:
                self._file.close()
            except OSError:
                self.failed = True


ADAPTER = "USB MIDI"            # in the name of the one this was made with


def bare(port: str) -> str:
    """The name without the number Windows gets behind it. That number is another one when something else is plugged in."""
    return re.sub(r" \d+$", "", port)


def find_port(name: str, ports: list[str]) -> int | None:
    """The place of this port in the list: with the same number if there are two of a kind, else with any."""
    same = [i for i, p in enumerate(ports) if p == name] or [i for i, p in enumerate(ports) if bare(p) == bare(name)]
    return same[0] if same else None


class MidiPort:
    """A real adapter, through python-rtmidi. name: a part of its name, or the whole names of its in and its out."""

    def __init__(self, name: str | tuple[str, str] = ADAPTER):
        import rtmidi
        self._in, self._out = rtmidi.MidiIn(), rtmidi.MidiOut()
        self.wanted = name
        self._in.ignore_types(sysex=False, timing=True, active_sense=True)
        try:
            self.in_name, self.out_name = self._open(self._in, "in"), self._open(self._out, "out")
        except BaseException:
            self.close()
            raise

    def _open(self, side, word: str) -> str:
        ports = side.get_ports()
        if isinstance(self.wanted, str):
            wanted, at = self.wanted, next((i for i, p in enumerate(ports) if self.wanted.lower() in p.lower()), None)
        else:
            wanted = self.wanted[word == "out"]
            at = find_port(wanted, ports)
        if at is None:
            seen = ", ".join(ports) or "none"
            raise LinkError(f"No MIDI {word} port called \"{wanted}\". Is the adapter plugged in? Ports seen: {seen}.")
        try:
            side.open_port(at)
        except Exception as e:
            raise LinkError(f"The adapter would not open ({e}). Close the program or the web page that uses MIDI.") from e
        return ports[at]

    def start(self, receive) -> None:
        self._in.set_callback(lambda event, _=None: receive(bytes(event[0])))

    def send(self, message: bytes) -> None:
        try:
            self._out.send_message(list(message))
        except Exception as e:
            raise LinkError(f"The adapter stopped taking messages ({e}). Is it still plugged in?") from e

    def present(self) -> bool:
        return self.in_name in self._in.get_ports() and self.out_name in self._out.get_ports()

    def close(self) -> None:
        for side in (self._in, self._out):
            try:
                side.close_port()
                side.delete()
            except Exception:
                pass


def list_ports() -> tuple[list[str], list[str]]:
    import rtmidi
    i, o = rtmidi.MidiIn(), rtmidi.MidiOut()
    try:
        return i.get_ports(), o.get_ports()
    finally:
        i.delete()
        o.delete()


class Link:
    """One request at a time, matched to its reply by command and number. `port` is a MidiPort or a sim.SimPort."""

    def __init__(self, port, log: RawLog | None = None):
        self.port, self.log = port, log
        self.damaged = 0
        self.listeners: list = []       # called with every message that is not a reply we asked for
        self.exclusive = threading.RLock()  # held for a whole request and reply
        self._state = threading.Condition()
        self._want: tuple[int, int | None] | None = None
        self._got: bytes | None = None
        self._broken = False            # a damaged message came while waiting
        port.start(self._receive)

    def _receive(self, message: bytes) -> None:
        if self.log:
            self.log.write("in ", message)
        if message[:5] == c.HEADER:
            if not c.intact(message):
                self.damaged += 1
                with self._state:
                    self._broken = True
                    self._state.notify_all()
                return
            with self._state:
                if self._want and self._want[0] == message[5] and self._want[1] in (None, message[6]):
                    self._got, self._want = message, None
                    self._state.notify_all()
                    return
        for listener in list(self.listeners):
            try:
                listener(message)
            except Exception as e:      # a broken listener must not stop MIDI coming in
                if self.log:
                    self.log.write("err", repr(e).encode("ascii", "replace"))

    def send(self, message: bytes, allow_store: bool = False, allow_global: bool = False) -> None:
        """The only way out. Refuses anything that could write stored memory unless allow_store is given.

        allow_store needs the owner's yes for that exact action. allow_global: another Global setting than our two is meant, to put it back."""
        message = bytes(message)        # one copy, so what was checked is what goes out
        if not allow_store:
            check_safe(message, allow_global)
        if self.log:
            self.log.write("out", message)
        self.port.send(message)

    def ask(self, request: bytes, op: int, number: int | None = None, timeout: float = 1.5, tries: int = 2) -> bytes:
        """Send a request and return the data of its reply, unpacked. After a damaged message it asks again at once."""
        silent = broken = 0
        with self.exclusive:
            while silent < tries and broken < 3:
                with self._state:
                    self._want, self._got, self._broken = (op, number), None, False
                self.send(request)
                with self._state:
                    self._state.wait_for(lambda: self._got is not None or self._broken, timeout)
                    got, self._got, self._want = self._got, None, None
                    silent, broken = silent + (not self._broken), broken + self._broken
                if got is not None:
                    return c.data_of(got)
        if broken:
            raise Damaged("The QS7 is answering, but its messages arrive damaged. Check the MIDI cables and the adapter.")
        raise NoReply("The QS7 is not answering. Check that it is on, both MIDI cables are in, and Global I/O is MIDI.")

    def close(self) -> None:
        self.port.close()
        if self.log:
            self.log.close()

