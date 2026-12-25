"""A simulated QS7. It stands in for the MIDI port, so everything above link.py runs unchanged.

Its rules for switching, loading and single edits are the ones measured on a real QS7 on 2026-12-24. The rest comes
from the spec, so a pass here is not proof about the real keyboard."""
from __future__ import annotations

import time

from . import codec as c

SOUNDS = c.ROOT / "library" / "factory-sounds.bin"      # banks 1 to 4, read from the real one


def _mix_name(bank: int, n: int) -> str:
    return f"{'My' if bank == 0 else 'P' + str(bank)} Mix {n:02}"


def make_program(name: str, n: int) -> bytes:
    data = c.put_name(bytes(350), c.PROGRAM_NAME_BIT, name)
    fixed = {"Sound Type": 0, "Low Limit": 0, "High Limit": 127}
    for s, start in enumerate(c.SOUND_BITS):
        for f in c.LAYOUT["sound"]:
            value = (int(s == 0) if f["name"] == "Sound Enable" else fixed[f["name"]] if f["name"] in fixed
                     else -f["offset"] if f["offset"] < 0 else (n * 7 + f["bit"]) % 99 if f["bits"] == 7 else 0)
            data = c.put(data, start + f["bit"], f["bits"], value)
    return data


def make_mix(name: str) -> bytes:
    data = c.put_name(bytes(138), c.MIX_NAME_BIT, name)
    for ch, start in enumerate(c.CHANNEL_BITS):
        values = [ch * 10 % 120, 1, int(ch < 2), 90, 7, 3, 100, 4, 2, 12, 0, 127, 1, 1, 1, 1, 1, 1, 1]
        for f, value in zip(c.LAYOUT["mix_channel"], values):
            data = c.put(data, start + f["bit"], f["bits"], value)
    return data


class SimPort:
    """listen: channel obeyed in Program mode. select: MIDI Program Select, raw. stale_reads: how many times the old
    sound is still reported after a switch. real: a mix dump and an edit of a part's bank or number load sounds from stored
    memory, as the real one does, and the preset sounds are the real ones when library/ has them. Off, neither loads
    anything and the sounds are made up, which two older tests still expect. stored: 640 programs to have in its memory
    instead, the User bank first, as practice.sounds() gives them. load_time: with real, the seconds a part
    needs to load, and what is sent to it meanwhile is lost. The rest are faults."""

    def __init__(self, listen: int = 2, select: int = 1, stale_reads: int = 0, dead: bool = False, silent: bool = False,
                 general_midi: bool = False, lose_in_backup: int = 0, no_mixes: bool = False,
                 real: bool = False, load_time: float = 0.0, now=time.monotonic, stored=None):
        self.listen, self.stale_reads, self.dead, self.silent = listen, stale_reads, dead, silent
        self.lose_in_backup, self.no_mixes = lose_in_backup, no_mixes
        self.real, self.load_time, self.now = real, 0.0, now
        self.stubborn: set[int] = set()     # Global bytes that will not change
        self.ignore_edits = 0               # how many of the next edits and edit buffer dumps get lost
        self.ignore_changes = 0             # how many of the next program changes get lost
        self.received: list[bytes] = []
        self.user_names = list(c.FACTORY["User"])
        self._stored = stored
        self._presets = SOUNDS.read_bytes() if real and not stored and SOUNDS.exists() else b""
        self.glob = bytearray([0, 0, 0, 65, 0, 0, 0, 12, 13, 91, 93, 7, 4, select, 0, 0, 0, int(general_midi), 1, 2])
        self.mode = self.bank = self.number = self.mix_bank = self.mix_number = 0
        self._banks = [0] * 17      # bank select counts only for the channel it came on
        self.edit: dict[int, bytes] = {}
        self.effects = [bytes(65), bytes(65)]
        self._loading, self._stale = None, 0
        self._arriving: dict[int, tuple[float, bytes]] = {}     # parts still loading: when it is done, and the sound
        self._load_program()
        self._load_mix()
        self.load_time = load_time      # only now, it was switched on long ago

    # what a person could do at the keyboard
    def store_program(self, n: int, name: str) -> None:
        self.user_names[n] = name

    def edits_to(self, name: str) -> int:
        start = c.edit_field(0, c.global_field(name), 0)[:8]
        return sum(m[:8] == start for m in self.received)

    # the port interface used by Link
    def start(self, receive) -> None:
        self._out = receive

    def present(self) -> bool:
        return True

    def close(self) -> None:
        pass

    def send(self, m: bytes) -> None:
        self.received.append(m)
        for slot, (when, sound) in list(self._arriving.items()):
            if self.now() >= when:
                self.edit[slot] = sound
                del self._arriving[slot]
        if m[0] == 0xF0:
            self._sysex(m)
        elif m[0] & 0xF0 == 0xB0 and m[1] == 0:
            self._banks[(m[0] & 15) + 1] = m[2]
        elif m[0] & 0xF0 == 0xC0:
            self._program_change((m[0] & 15) + 1, m[1])

    def _sound(self, bank: int, n: int) -> bytes:
        if self._stored:
            return self._stored[bank * 128 + n]
        if bank and self._presets:
            return self._presets[((bank - 1) * 128 + n) * 350:][:350]
        return make_program((self.user_names if bank == 0 else c.FACTORY[c.BANKS[bank]])[n], n)

    def _load_program(self) -> None:
        self.edit[0] = self._sound(self.bank, self.number)
        self.effects[0] = bytes(self.number + i for i in range(65))

    def _load_mix(self) -> None:
        self.mix = make_mix(_mix_name(self.mix_bank, self.mix_number))
        for slot in range(1, 17):
            self._load_part(slot)
        self.effects[1] = bytes(self.mix_number + i for i in range(65))

    def _load_part(self, slot: int) -> None:
        """The sound the mix names for this part, from stored memory. No card is in, so card sounds change nothing."""
        start = c.CHANNEL_BITS[slot - 1]
        number, bank = c.get(self.mix, start, 7), c.get(self.mix, start + 7, 4)
        if bank >= len(c.BANKS):
            return
        sound = self._sound(bank, number)
        if self.load_time:
            self._arriving[slot] = self.now() + self.load_time, sound
        else:
            self.edit[slot] = sound

    def _program_change(self, channel: int, number: int) -> None:
        select = self.glob[13]
        if self.dead:
            return
        if self.ignore_changes:
            self.ignore_changes -= 1
            return
        if self.mode == 0:
            if select != 1 or channel != self.listen:       # seen on hardware: a channel setting is ignored here
                return
            self.number = number
            if not self.glob[17]:
                self.bank = self._banks[channel]
            self._begin(self._load_program)
        elif select == channel + 1 and number < 100 and not self.no_mixes:
            self.mix_bank, self.mix_number = self._banks[channel], number
            self._begin(self._load_mix)

    def _begin(self, load) -> None:
        self._loading, self._stale = load, self.stale_reads
        if not self._stale:
            self._finish()

    def _finish(self) -> None:
        load, self._loading = self._loading, None
        load()

    def _reply(self, message: bytes) -> None:
        if not self.silent:
            self._out(message)

    def _kept(self, was: bytes, new: bytes) -> bytes:
        """What the real QS7 holds after a program dump: the unused end of a drum layer keeps its own leftovers."""
        for start in c.SOUND_BITS if self.real else ():
            if c.get(new, start, 1):
                new = c.put(new, start + 660, 20, c.get(was, start + 660, 20) ^ 0b1101)
        return new

    def _sysex(self, m: bytes) -> None:
        op, n = m[5], m[6]
        if op in (c.EDIT, c.EDIT_PROGRAM, c.EDIT_EFFECTS, c.MIX) and self.ignore_edits:
            self.ignore_edits -= 1
            return
        if op in (c.ASK_EDIT_PROGRAM, c.ASK_MIX) and self._loading:
            if self._stale:
                self._stale -= 1
            else:
                self._finish()
        if op == c.ASK_GLOBAL:
            self._reply(c.dump(c.GLOBAL, 0, bytes(self.glob)))
        elif op == c.ASK_EDIT_PROGRAM:
            self._reply(c.dump(c.EDIT_PROGRAM, n, self.edit[n]))
        elif op == c.ASK_USER_PROGRAM:
            self._reply(c.dump(c.USER_PROGRAM, n, self._sound(0, n)))
        elif op == c.ASK_MIX:
            self._reply(c.dump(c.MIX, n, self.mix if n == 100 else make_mix(_mix_name(0, n))))
        elif op == c.ASK_EDIT_EFFECTS:
            self._reply(c.dump(c.EDIT_EFFECTS, n, self.effects[n]))
        elif op == c.SELECT_MODE:
            self.mode = n
        elif op == c.EDIT_PROGRAM:
            self.edit[n] = self._kept(self.edit[n], c.data_of(m))
        elif op == c.EDIT_EFFECTS:
            self.effects[n] = c.data_of(m)
        elif op == c.MIX and n == 100:
            self.mix = c.data_of(m)
            for slot in range(1, 17) if self.real else ():
                self._load_part(slot)
        elif op == c.EDIT:
            self._edit(m)
        elif op == c.ASK_ALL:
            self._send_everything()

    def _send_everything(self) -> None:
        everything = [c.dump(c.USER_PROGRAM, i, self._sound(0, i)) for i in range(128)]
        everything += [c.dump(c.MIX, i, make_mix(_mix_name(0, i))) for i in range(100)]
        everything += [c.dump(c.USER_EFFECTS, i, bytes(65)) for i in range(128)]
        everything += [c.dump(c.GLOBAL, 0, bytes(self.glob))]
        for i, message in enumerate(everything, 1):
            if i != self.lose_in_backup:
                self._reply(message)

    def _edit(self, m: bytes) -> None:
        mode, func, sound, page = m[6] >> 5, m[6] & 31, m[7] >> 5, m[7] & 31
        channel, pot = m[8] >> 3, m[8] >> 1 & 3
        value = c.signed((m[8] & 1) << 7 | m[9])
        hit = lambda table: next((f for f in c.LAYOUT[table] if (f["func"], f["page"], f["pot"]) == (func, page, pot)), None)

        def store(data: bytes, start: int, f: dict) -> bytes:
            raw = value - min(f["offset"], 0)
            return c.put(data, start + f["bit"], f["bits"], max(0, min(f.get("max", (1 << f["bits"]) - 1), raw)))

        if mode == 0 and (f := hit("global")) and f["byte"] not in self.stubborn:
            self.glob[f["byte"]] = value & 0xFF
        elif mode == 1 and self.mode == 1:
            if func == 6 and page < 10 and pot == 0:
                self.mix = store(self.mix, 0, {"bit": c.MIX_NAME_BIT + 7 * page, "bits": 7, "offset": 0})
            elif f := hit("mix_common"):
                self.mix = store(self.mix, 0, f)
            elif f := hit("mix_channel"):
                self.mix = store(self.mix, c.CHANNEL_BITS[channel], f)
                if self.real and f["section"] == "Program":     # the bank or the number, each loads the sound
                    self._load_part(channel + 1)
        elif mode == 2 and (f := hit("sound")):
            slot = channel + 1 if self.mode else 0
            self.edit[slot] = store(self.edit[slot], c.SOUND_BITS[sound], f)
