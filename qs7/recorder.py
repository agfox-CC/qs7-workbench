"""The QS7's sound through an audio interface, left and right, straight from the device (WASAPI, exclusive mode).

Why straight: Windows takes the inputs of an interface for a microphone and puts its Voice Clarity effect on them. On 2026-12-24 it
turned a steady organ tone down by up to 12 dB when the left side was silent. In exclusive mode nothing of Windows touches the sound.
The input is always found by its name, never by a number: a number may be a microphone.
Windows only for now, with nothing to install. On another system only Input needs a twin."""
from __future__ import annotations

import ctypes
import sys
import time
import uuid
import warnings
import wave
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Sequence

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop                      # in Python until 3.12, which this project stays on

RATE = 48000
WIDTH = 4                               # bytes of one number here, whatever the interface sends
IN_USE, BAD_SIZE, BAD_FORMAT = 0x8889000A, 0x88890019, 0x88890008


class RecorderError(Exception):
    """In words for him."""


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD), ("rate", wintypes.DWORD), ("bytes_a_second", wintypes.DWORD),
                ("align", wintypes.WORD), ("bits", wintypes.WORD), ("more", wintypes.WORD),
                ("valid", wintypes.WORD), ("sides", wintypes.DWORD), ("kind", ctypes.c_byte * 16)]


class _Key(ctypes.Structure):
    _fields_ = [("group", ctypes.c_byte * 16), ("number", wintypes.DWORD)]


class _Value(ctypes.Structure):
    _fields_ = [("type", wintypes.WORD), ("reserved", wintypes.WORD * 3), ("text", ctypes.c_wchar_p), ("more", ctypes.c_void_p)]


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


ENUMERATOR, I_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
I_CLIENT, I_CAPTURE = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
PCM = _guid("00000001-0000-0010-8000-00AA00389B71")
NAME = _Key(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)


class _Com:
    """One Windows object, called by the place of each function in its table."""

    def __init__(self, at: ctypes.c_void_p):
        self.at = at

    def call(self, place: int, *args) -> int:
        table = ctypes.cast(ctypes.cast(self.at, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        kinds = [ctypes.c_void_p if isinstance(a, (_Com, type(None))) else ctypes.c_longlong if isinstance(a, int) else type(a) for a in args]
        kinds = [ctypes.c_void_p if k.__name__ == "CArgObject" else k for k in kinds]
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(table[place])(
            self.at, *(a.at if isinstance(a, _Com) else a for a in args)) & 0xFFFFFFFF

    def get(self, place: int, *args) -> "_Com":
        """A function whose last argument gives another object."""
        out = ctypes.c_void_p()
        _good(self.call(place, *args, ctypes.byref(out)))
        return _Com(out)

    def free(self) -> None:
        if self.at:
            self.call(2)
            self.at = None


def _good(code: int, what: str = "talk to the audio interface") -> None:
    if code & 0x80000000:
        raise RecorderError("Another program is using the audio interface. Close it and try again." if code == IN_USE else
                            f"Windows could not {what} (error {code:08X}).")


def _devices() -> list[tuple[str, _Com]]:
    if sys.platform != "win32":
        raise RecorderError("Recording works on Windows only so far.")
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 0)
    at = ctypes.c_void_p()
    _good(ole.CoCreateInstance(ctypes.byref(ENUMERATOR), None, 23, ctypes.byref(I_ENUMERATOR), ctypes.byref(at)) & 0xFFFFFFFF)
    top = _Com(at)
    every, count, found = top.get(3, 1, 1), ctypes.c_uint(), []         # inputs that are there now
    _good(every.call(3, ctypes.byref(count)))
    for i in range(count.value):
        device = every.get(4, i)
        store, value = device.get(4, 0), _Value()
        name = value.text if store.call(5, ctypes.byref(NAME), ctypes.byref(value)) == 0 else None
        found.append((value.text or name or "", device))
        ole.PropVariantClear(ctypes.byref(value))
        store.free()
    every.free()
    top.free()
    return found


def one_of(part: str, names: list[str]) -> int:
    """The one input with this in its name. Never a guess."""
    fits = [i for i, name in enumerate(names) if part.casefold() in name.casefold()]
    if len(fits) != 1:
        there = ", ".join(filter(None, names)) or "none at all"
        if not part:
            raise RecorderError(f"Which audio input is it? Say so with --input and a part of its name. There is: {there}." if fits
                                else "No audio input is there. Plug the audio interface in and switch it on.")
        raise RecorderError(f'{"More than one" if fits else "No"} audio input has "{part}" in its name. There is: {there}.')
    return fits[0]


def awake(packet: bytes, frame: int) -> bytes:
    """Without the zeros at its start. One maker's driver sends a tenth of a second of them before the sound, which would come late by that."""
    return packet[(len(packet) - len(packet.lstrip(b"\0"))) // frame * frame:]


def enough(now: float, stop: Sequence[tuple[float, float, float]]) -> tuple[float, float] | None:
    """The level and the seconds of quiet that end a recording at this moment. stop: from which second on, level in dB, seconds of quiet."""
    return next(((level, quiet) for after, level, quiet in reversed(stop) if now > after), None)


class Input:
    """An audio interface, taken for this program alone while it is open."""

    def __init__(self, part: str):
        devices = _devices()
        self.name, device = devices[one_of(part, [name for name, _ in devices])]
        self.client = device.get(3, ctypes.byref(I_CLIENT), 23, None)
        for bits, valid in ((32, 24), (24, 24), (32, 32), (16, 16)):
            form = _Format(0xFFFE, 2, RATE, RATE * bits // 4, bits // 4, bits, 22, valid, 3, PCM)
            if self.client.call(7, 1, ctypes.byref(form), None) == 0:
                break
        else:
            raise RecorderError(f"{self.name} does not give two sides at 48 kHz.")
        self.bits, length = bits, 2_000_000                             # a fifth of a second, in Windows' units
        code = self.client.call(3, 1, 0, length, 0, ctypes.byref(form), None)
        if code == BAD_SIZE:
            size = ctypes.c_uint()
            _good(self.client.call(4, ctypes.byref(size)))
            self.client.free()
            self.client = device.get(3, ctypes.byref(I_CLIENT), 23, None)
            code = self.client.call(3, 1, 0, round(10_000_000 * size.value / RATE), 0, ctypes.byref(form), None)
        _good(code, f"open {self.name}")
        self.capture = self.client.get(14, ctypes.byref(I_CAPTURE))
        device.free()

    def record(self, seconds: float, events: list[tuple[float, Callable[[], None]]] = (),
               stop: Sequence[tuple[float, float, float]] = ()) -> bytes:
        """Records, and does each event at its second. The first sample is second 0. What is still to do when it ends early is done then.
        stop: when it may end early, see enough()."""
        size, todo, parts, have, looked, want = self.bits // 8, sorted(events, key=lambda e: e[0]), [], 0, 0, round(seconds * RATE)
        data, frames, flags = ctypes.c_void_p(), ctypes.c_uint(), wintypes.DWORD()
        _good(self.client.call(12))
        _good(self.client.call(10), f"start {self.name}")
        start, broken = time.perf_counter(), False
        try:
            while have < want:
                now = time.perf_counter() - start
                while todo and todo[0][0] <= now:
                    todo.pop(0)[1]()
                while self.capture.call(3, ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), None, None) == 0 and frames.value:
                    packet = ctypes.string_at(data, frames.value * 2 * size)
                    if not have and now < .3:
                        packet = awake(packet, 2 * size)
                    broken |= bool(flags.value & 1 and have)            # a gap: the computer was too busy
                    parts.append(packet)
                    have += len(packet) // (2 * size)
                    _good(self.capture.call(4, frames.value))
                if (rule := enough(now, stop)) and have > looked + RATE // 10:
                    looked, last = have, b"".join(parts[-1000:])[-round(rule[1] * RATE) * 2 * size:]
                    if audioop.rms(last, size) < 10 ** (rule[0] / 20) * 2 ** (8 * size - 1):
                        break
                if now > seconds + 2:
                    raise RecorderError(f"The recording from {self.name} stopped early.")
                time.sleep(max(.001, min(.01, todo[0][0] - (time.perf_counter() - start) if todo else .01)))
        finally:
            self.client.call(11)
            for _, do in todo:                                          # above all the end of a note
                do()
        if broken:
            raise RecorderError("The recording has a gap, because the computer was too busy.")
        return audioop.lin2lin(b"".join(parts)[:want * 2 * size], size, WIDTH)

    def close(self) -> None:
        self.capture.free()
        self.client.free()


def save(path: Path, sound: bytes) -> None:
    """24 bit, which any player opens."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(3)
        f.setframerate(RATE)
        f.writeframes(audioop.lin2lin(sound, WIDTH, 3))


def load(path: Path) -> bytes:
    with wave.open(str(path), "rb") as f:
        return audioop.lin2lin(f.readframes(f.getnframes()), f.getsampwidth(), WIDTH)
