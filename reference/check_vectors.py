"""Independent Python check of the QS7 data files. Standard library only.

    python reference/check_vectors.py                  checks the layout and the test vectors
    python reference/check_vectors.py backup.syx       also decodes a real backup file

The functions here are small and correct against the vectors, so they are a fair starting point for the codec.
"""
import json, pathlib, sys

HERE = pathlib.Path(__file__).parent
LAYOUT = json.loads((HERE / "sysex_layout.json").read_text(encoding="utf-8"))
VEC = json.loads((HERE / "test_vectors.json").read_text(encoding="utf-8"))
FACT = json.loads((HERE / "factory_programs.json").read_text(encoding="utf-8"))
HEADER = bytes([0xF0, 0x00, 0x00, 0x0E, 0x0E])
NOTE = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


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


def name_at(data: bytes, bit: int) -> str:
    return "".join(chr(32 + get(data, bit + 7 * i, 7)) for i in range(10)).rstrip()


def shown(field: dict, raw: int) -> str:
    labels, value = field["labels"], raw + field["offset"]
    if labels == "note":
        return f"{NOTE[raw % 12]}{raw // 12 - 2}"
    if labels:
        return str(labels[raw]) if raw < len(labels) else str(raw)
    return f"+{value}" if field["offset"] < 0 and value > 0 else str(value)


def edit(mode, func, page, pot, value, sound=0, channel=0) -> bytes:
    """Command 10h, change one parameter. sound is 0-3, channel is 0-15, value is the real signed value."""
    v = value & 0xFF
    return HEADER + bytes([0x10, mode << 5 | func, sound << 5 | page, channel << 3 | pot << 1 | v >> 7, v & 0x7F, 0xF7])


def body(message: bytes, length: int) -> bytes:
    return unpack(message[7:-1], length)


def split_syx(blob: bytes):
    start = 0
    while (start := blob.find(0xF0, start)) >= 0:
        end = blob.index(0xF7, start) + 1
        yield blob[start:end]
        start = end


def check(label, ok):
    print(("PASS  " if ok else "FAIL  ") + label)
    return ok


def main():
    ok = True
    for v in VEC["pack"]:
        d, p = bytes.fromhex(v["data"]), bytes.fromhex(v["packed"])
        ok &= check(f"pack and unpack {v['length']} bytes", pack(d) == p and unpack(p, len(d)) == d)
    for key in ("sound", "mix_channel"):
        at, gap = 0, False
        for f in LAYOUT[key]:
            gap |= f["bit"] != at
            at += f["bits"]
        ok &= check(f"{key}: {len(LAYOUT[key])} fields with no gaps or overlaps, {at} bits", not gap)
    for e in VEC["edit"]:
        m = edit(e["mode"], e["func"], e["page"], e["pot"], e["value"], e["sound_index"], e["channel_index"])
        ok &= check("edit: " + e["what"], m == bytes.fromhex(e["message"]))
    d = body(bytes.fromhex(VEC["program"]["message"]), 350)
    same = name_at(d, 8) == VEC["program"]["name"]
    for s, fields in enumerate(VEC["program"]["sounds"]):
        for f, want in zip(LAYOUT["sound"], fields):
            raw = get(d, LAYOUT["sizes"]["program"]["sound_start_bytes"][s] * 8 + f["bit"], f["bits"])
            same &= raw == want["raw"] and shown(f, raw) == want["shown"]
    ok &= check("decode a whole program, 4 sounds, every field", same)
    d = body(bytes.fromhex(VEC["mix"]["message"]), 138)
    same = name_at(d, 5) == VEC["mix"]["name"]
    for ch in VEC["mix"]["channels"]:
        for f, want in zip(LAYOUT["mix_channel"], ch["fields"]):
            raw = get(d, (10 + 8 * (ch["channel"] - 1)) * 8 + f["bit"], f["bits"])
            same &= raw == want["raw"] and shown(f, raw) == want["shown"]
    ok &= check("decode a mix, channels 1, 2 and 16, every field", same)
    ok &= check("factory lists have 128 names each", all(len(FACT[b]) == 128 for b in ("User", "Preset 1", "Preset 2", "Preset 3", "GenMIDI")))

    for path in sys.argv[1:]:
        programs, mixes, count = {}, {}, {}
        for m in split_syx(pathlib.Path(path).read_bytes()):
            if m[:5] != HEADER:
                continue
            count[m[5]] = count.get(m[5], 0) + 1
            if m[5] == 0x00:
                programs[m[6]] = name_at(body(m, 350), 8)
            elif m[5] == 0x0E:
                mixes[m[6]] = name_at(body(m, 138), 5)
        print(f"\n{path}\nMessages by command:", {f"{k:02X}": v for k, v in sorted(count.items())})
        ok &= check("complete backup: 128 programs, 100 mixes, 128 effects, 1 global", count == {0: 128, 0x0E: 100, 6: 128, 0x0A: 1})
        for n, name in sorted(programs.items()):
            print(f"  Program {n:03} {name:<10}" + ("" if name == FACT["User"][n] else f"   factory: {FACT['User'][n]}"))
        for n, name in sorted(mixes.items()):
            print(f"  Mix {n:02} {name}")
    print("\nAll good." if ok else "\nSomething failed.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
