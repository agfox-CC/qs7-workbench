"""QS7 SysEx: packing, fields, names and message building. Offsets count F0 as byte 0. See PROTOCOL.md."""
from __future__ import annotations

import functools
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "reference"
LAYOUT = json.loads((REFERENCE / "sysex_layout.json").read_text(encoding="utf-8"))
FACTORY = json.loads((REFERENCE / "factory_programs.json").read_text(encoding="utf-8"))

HEADER = bytes([0xF0, 0x00, 0x00, 0x0E, 0x0E])
BANKS = ("User", "Preset 1", "Preset 2", "Preset 3", "GenMIDI")
COUNT = {"prog": 128, "mix": 100}
NOTE = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

USER_PROGRAM, ASK_USER_PROGRAM = 0x00, 0x01
EDIT_PROGRAM, ASK_EDIT_PROGRAM = 0x02, 0x03
USER_EFFECTS, ASK_USER_EFFECTS = 0x06, 0x07
EDIT_EFFECTS, ASK_EDIT_EFFECTS = 0x08, 0x09
GLOBAL, ASK_GLOBAL = 0x0A, 0x0B
ASK_ALL, SELECT_MODE = 0x0C, 0x0D
MIX, ASK_MIX = 0x0E, 0x0F
EDIT = 0x10
MIX_EDIT_BUFFER = 100

DATA_SIZE = {USER_PROGRAM: 350, EDIT_PROGRAM: 350, USER_EFFECTS: 65, EDIT_EFFECTS: 65, GLOBAL: 20, MIX: 138}
MESSAGE_SIZE = {op: 8 + -(-size * 8 // 7) for op, size in DATA_SIZE.items()}
PROGRAM_NAME_BIT, MIX_NAME_BIT = 8, 5
SOUND_BITS = tuple(8 * b for b in LAYOUT["sizes"]["program"]["sound_start_bytes"])
CHANNEL_BITS = tuple(80 + 64 * c for c in range(16))


def pack(data: bytes) -> bytes:
    """8-bit data to 7-bit MIDI bytes: one long bit stream, lowest bit first."""
    n = int.from_bytes(data, "little")
    return bytes((n >> (7 * i)) & 0x7F for i in range(-(-len(data) * 8 // 7)))


def unpack(midi: bytes, length: int) -> bytes:
    n = 0
    for i, b in enumerate(midi):
        n |= (b & 0x7F) << (7 * i)
    return (n & ((1 << (8 * length)) - 1)).to_bytes(length, "little")


def get(data: bytes, bit: int, bits: int) -> int:
    return (int.from_bytes(data, "little") >> bit) & ((1 << bits) - 1)


def put(data: bytes, bit: int, bits: int, value: int) -> bytes:
    mask = ((1 << bits) - 1) << bit
    n = int.from_bytes(data, "little") & ~mask | (value << bit) & mask
    return n.to_bytes(len(data), "little")


def signed(byte: int) -> int:
    return byte - 256 if byte > 127 else byte


def _name(data: bytes, bit: int) -> str:
    return "".join(chr(32 + get(data, bit + 7 * i, 7)) for i in range(10)).rstrip()


def put_name(data: bytes, bit: int, name: str) -> bytes:
    for i, ch in enumerate(name[:10].ljust(10)):
        data = put(data, bit + 7 * i, 7, ord(ch) - 32)
    return data


def program_name(data: bytes) -> str:
    return _name(data, PROGRAM_NAME_BIT)


def mix_name(data: bytes) -> str:
    return _name(data, MIX_NAME_BIT)


def shown(field: dict, raw: int) -> str:
    """How the QS7 words a program or mix setting."""
    labels, value = field["labels"], raw + field["offset"]
    if labels == "note":
        return f"{NOTE[raw % 12]}{raw // 12 - 2}"
    if labels:
        return str(labels[raw]) if raw < len(labels) else str(raw)
    return f"+{value}" if field["offset"] < 0 and value > 0 else str(value)


def shown_global(field: dict, byte: int) -> str:
    if field["labels"]:
        return field["labels"][byte] if byte < len(field["labels"]) else str(byte)
    if field["signed"]:
        value = signed(byte)
        return f"+{value}" if value > 0 else str(value)
    return str(byte)


def sysex(*body: int) -> bytes:
    return HEADER + bytes(body) + b"\xF7"


def dump(op: int, number: int, data: bytes) -> bytes:
    if len(data) != DATA_SIZE[op]:
        raise ValueError(f"command {op:02X} carries {DATA_SIZE[op]} bytes, got {len(data)}")
    return sysex(op, number, *pack(data))


def edit(mode: int, func: int, page: int, pot: int, value: int, sound: int = 0, channel: int = 0) -> bytes:
    """Command 10, change one setting. sound is 0-3, channel is 0-15, value is the real signed value."""
    v = value & 0xFF
    return sysex(EDIT, mode << 5 | func, sound << 5 | page, channel << 3 | pot << 1 | v >> 7, v & 0x7F)


def edit_field(mode: int, field: dict, value: int, sound: int = 0, channel: int = 0) -> bytes:
    return edit(mode, field["func"], field["page"], field["pot"], value, sound, channel)


def is_qs7(message: bytes) -> bool:
    return len(message) >= 7 and message[:5] == HEADER and message[-1] == 0xF7


def intact(message: bytes) -> bool:
    """A QS7 message of the right length with nothing but data bytes inside."""
    return (is_qs7(message) and message[1:-1].isascii()
            and len(message) == MESSAGE_SIZE.get(message[5], len(message)))


@functools.lru_cache(maxsize=512)
def heard(program: bytes) -> bytes:
    """A program without the bits that hold no sound: the drum number picked on the panel, and the spare end of a
    drum layer, which the QS7 fills with leftovers. Two programs that sound the same are equal here."""
    for start in SOUND_BITS:
        at, bits = (649, 31) if get(program, start, 1) else (676, 4)
        program = put(program, start + at, bits, 0)
    return program


def data_of(message: bytes) -> bytes:
    return unpack(message[7:-1], DATA_SIZE[message[5]])


def split_syx(blob: bytes) -> list[bytes]:
    out, start = [], 0
    while (start := blob.find(0xF0, start)) >= 0:
        end = blob.find(0xF7, start) + 1
        if not end:
            out.append(blob[start:])
            break
        out.append(blob[start:end])
        start = end
    return out


def find_field(table: str, section: str, name: str) -> dict:
    return next(f for f in LAYOUT[table] if f["section"] == section and f["name"] == name)


def global_field(name: str) -> dict:
    return next(f for f in LAYOUT["global"] if f["name"] == name)
