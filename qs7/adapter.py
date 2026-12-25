"""Finds the MIDI adapter the QS7 is on. Adapters have all sorts of names, so each is asked for the QS7's Global settings: only a
QS7 answers that, and being asked changes nothing in whatever else is plugged in."""
from __future__ import annotations

import dataclasses
import pathlib
import time
from dataclasses import dataclass

from . import codec as c
from .keyboard import SOON, Setup
from .link import ADAPTER, Damaged, Link, LinkError, MidiPort, RawLog, bare, find_port, list_ports

NOT_A_CABLE = ("microsoft gs wavetable", "midi mapper")     # Windows' own synth, and what older ones have in front of it
AGAIN = 5.0         # seconds until the ports are asked again when none answered. Each time it takes twice as long


class Ports:
    """The MIDI ports of this computer."""

    def names(self) -> tuple[list[str], list[str]]:
        return list_ports()

    def listen(self, number: int, receive):
        """Opens one input. What comes back has a close()."""
        import rtmidi
        side = rtmidi.MidiIn()
        side.ignore_types(sysex=False, timing=True, active_sense=True)
        side.set_callback(lambda event, _=None: receive(bytes(event[0])))
        return _Side(side, number)

    def talk(self, number: int):
        """Opens one output. What comes back has a send() and a close()."""
        import rtmidi
        return _Side(rtmidi.MidiOut(), number)

    def open(self, adapter: tuple[str, str]) -> MidiPort:
        return MidiPort(adapter)


class _Side:
    def __init__(self, side, number: int):
        self._side = side
        try:
            side.open_port(number)
        except BaseException:
            self.close()
            raise

    def send(self, message: bytes) -> None:
        self._side.send_message(list(message))

    def close(self) -> None:
        try:
            self._side.close_port()
            self._side.delete()
        except Exception:
            pass


@dataclass(frozen=True)
class Heard:
    adapter: tuple[str, str] | None = None      # the names of the in and the out the QS7 is on. None: nothing answered
    there: tuple[str, ...] = ()                 # everything that is plugged in
    busy: tuple[str, ...] = ()                  # what would not open: another program has it
    damaged: bool = False                       # something answered, but in pieces


class _Everywhere:
    """Stands in for a port while the QS7 is looked for: one output after the other, and all inputs at once, because the two
    sides of an adapter may have different names."""

    def __init__(self, ports: Ports, ins: list[tuple[int, str]]):
        self.busy, self.answered, self.out = [], "", None
        self._open, self._receive = [], lambda message: None
        for number, name in ins:
            try:
                self._open.append(ports.listen(number, lambda message, name=name: self._heard(name, message)))
            except Exception:
                self.busy.append(name)

    def _heard(self, name: str, message: bytes) -> None:
        if c.is_qs7(message) and message[5] == c.GLOBAL:
            self.answered = name
        self._receive(message)

    def start(self, receive) -> None:
        self._receive = receive

    def send(self, message: bytes) -> None:
        try:
            self.out.send(message)
        except Exception as e:
            raise LinkError(str(e)) from e

    def close(self) -> None:
        for side in self._open:
            side.close()


def _cables(names: list[str]) -> list[tuple[int, str]]:
    return [(i, name) for i, name in enumerate(names) if not any(own in name.lower() for own in NOT_A_CABLE)]


def _names(ports: Ports) -> tuple[list[str], list[str]]:
    try:
        return ports.names()
    except Exception:       # the MIDI system itself is away for a moment while something is plugged in
        return [], []


def search(ports: Ports | None = None, first: tuple[str, str] | None = None, wait: float = SOON, log: RawLog | None = None) -> Heard:
    """Ask on every output until a QS7 answers. first: the one it was on before, so that nothing else is asked if it still is."""
    ports = ports or Ports()
    ins, outs = map(_cables, _names(ports))
    outs.sort(key=lambda out: not first or bare(out[1]) != bare(first[1]))
    there, busy, damaged = tuple(dict.fromkeys(bare(name) for _, name in ins + outs)), [], False
    everywhere = _Everywhere(ports, ins)
    link = Link(everywhere, log)
    try:
        for _ in range(2):
            for number, name in outs:
                try:
                    everywhere.out = ports.talk(number)
                except Exception:
                    busy.append(name)
                    continue
                try:
                    for _ in range(2):          # twice, so that a late answer to the port before does not count for this one
                        link.ask(c.sysex(c.ASK_GLOBAL), c.GLOBAL, timeout=wait, tries=1)
                    return Heard((everywhere.answered, name), there)
                except Damaged:
                    damaged = True
                except LinkError:
                    pass
                finally:
                    everywhere.out.close()
    finally:
        link.close()
    return Heard(None, there, tuple(dict.fromkeys(bare(name) for name in everywhere.busy + busy)), damaged)


class Remembered:
    """The adapter the program uses every day: the one config.json names. When that one is gone, any other the QS7 answers on takes
    its place there. A config.json without a name in it means the one called USB MIDI and no other."""

    def __init__(self, config, ports: Ports | None = None, wait: float = SOON, now=time.monotonic):
        self.config, self.ports, self.wait, self.now = pathlib.Path(config), ports or Ports(), wait, now
        self._setup, self._any = None, not self.config.exists()
        try:
            self._setup = Setup.load(self.config)
            self._any = self._any or self._setup.adapter is not None
        except LinkError:
            self._any = True            # it cannot be read, and is left as it is
        self.adapter = self._setup.adapter if self._setup else None
        self._asked, self._next, self._pause = None, 0.0, AGAIN

    def there(self) -> bool:
        ins, outs = _names(self.ports)
        return self._now(ins, outs) is not None or self._any and self._look(ins, outs)

    def open(self) -> MidiPort:
        found = self._now(*_names(self.ports))
        if not found:
            raise LinkError("The MIDI adapter is not plugged in.")
        return self.ports.open(found)

    def _now(self, ins: list[str], outs: list[str]) -> tuple[str, str] | None:
        """What its two sides are called at the moment."""
        if self.adapter:
            at = [find_port(name, names) for name, names in zip(self.adapter, (ins, outs))]
        else:
            at = [next((i for i, name in enumerate(names) if ADAPTER.lower() in name.lower()), None) for names in (ins, outs)]
        return None if None in at else (ins[at[0]], outs[at[1]])

    def _look(self, ins: list[str], outs: list[str]) -> bool:
        """Right away when something else is plugged in, and less and less often as long as nothing is."""
        if (ins, outs) != self._asked:
            self._asked, self._pause = (ins, outs), AGAIN
        elif self.now() < self._next:
            return False
        else:
            self._pause *= 2
        found = search(self.ports, self.adapter, self.wait, RawLog(self.config.parent / "logs")).adapter
        self._next = self.now() + self._pause
        if not found:
            return False
        self.adapter = found
        if self._setup:
            self._setup = dataclasses.replace(self._setup, adapter=found)
            try:
                self._setup.save(self.config)
            except OSError:
                pass                    # it is looked for again the next time
        return True
