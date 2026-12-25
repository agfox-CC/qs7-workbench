"""Checks run against whatever is on the other end of the link. Each returns (all good, lines for the report).

They leave MIDI Program Select and Master Pitch as found. An edit not yet stored on the QS7 is lost, as with any
sound change."""
from __future__ import annotations

import collections

from . import codec as c
from .keyboard import GENERAL_MIDI, QS7, compare
from .link import LinkError

STUCK = 5


def _guarded(qs7: QS7, lines: list[str], job) -> bool:
    """Run a check. A failure or Ctrl+C becomes the last line, so the report keeps everything read before it."""
    try:
        with qs7.keeping_settings():
            return job()
    except (LinkError, KeyboardInterrupt) as e:
        lines.append(f"Stopped: {e or 'interrupted.'}")
        return False


def _label(kind: str, bank: int, n: int) -> str:
    return f"{c.BANKS[bank]} {n:0{3 if kind == 'prog' else 2}}"


def presets(qs7: QS7, kind: str, banks, first=0, last=None, say=lambda t: None):
    """Step through preset sounds by switching, and read each name. Also returns the names, by bank."""
    lines, found, tally = [], {}, collections.Counter()
    last = c.COUNT[kind] - 1 if last is None else min(last, c.COUNT[kind] - 1)
    choices = [(bank, n) for bank in banks for n in range(first, last + 1)]
    good = _guarded(qs7, lines, lambda: _presets(qs7, kind, choices, say, lines, found, tally))
    if tally["new"]:
        lines.insert(0, f"{tally['new']} names read for the first time, nothing to compare them with.")
    if tally["named"]:
        lines.insert(0, f"{tally['right']} of {tally['named']} match.")
    return good, lines, found


def _presets(qs7: QS7, kind: str, choices, say, lines, found, tally) -> bool:
    if qs7.read_global()[17]:
        lines.append(f"Stopped: {GENERAL_MIDI}")
        return False
    qs7.prepare(kind)
    before, run = qs7.sound_name(kind), 0
    for i, (bank, n) in enumerate(choices):
        label, want = _label(kind, bank, n), qs7.expected_name(kind, bank, n)
        name = qs7.load(kind, bank, n, want)
        proven = want is not None or name != before
        if not proven:      # really the same name, or did it not move? Come at it from somewhere else
            detour = qs7.load(kind, bank, (n + 50) % c.COUNT[kind], None)
            name = qs7.load(kind, bank, n, None)
            proven = name != detour and detour != before
        run, before = (run + 1 if i and name == before else 1), name
        if want is not None:
            tally["named"] += 1
            tally["right"] += name == want
            if name != want:
                lines.append(f"  {label}: on record \"{want}\", QS7 says \"{name}\"")
        elif proven:
            tally["new"] += 1
        else:
            tally["unproven"] += 1
            lines.append(f"  {label}: not recorded. The QS7 says \"{name}\", but it may not have moved.")
        if proven:
            found.setdefault(c.BANKS[bank], {})[n] = name
        if n % 10 == 0:
            say(f"{label} {name}")
        if run >= STUCK:
            lines.append(f"Stuck on \"{name}\" at {label}. Stopped.")
            return False
    return tally["right"] == tally["named"] and not tally["unproven"]


def user_bank(qs7: QS7, say=lambda t: None):
    """Read the stored User names. Differences from the factory list are the owner's own sounds, not faults."""
    lines: list[str] = []

    def job() -> bool:
        own = 0
        for n in range(128):
            name, factory = qs7.read_user_name("prog", n), c.FACTORY["User"][n].rstrip()
            if name != factory:
                own += 1
                lines.append(f"  Program {n:03} {name}  (factory: {factory})")
            if n % 20 == 0:
                say(f"User program {n:03} {name}")
        lines.insert(0, f"128 User programs read, {128 - own} still have their factory name.")
        lines.append("User mixes:")
        for n in range(100):
            lines.append(f"  Mix {n:02} {qs7.read_user_name('mix', n)}")
        return True

    return _guarded(qs7, lines, job), lines


EDITS = [   # kind, edit mode, table, section, name, values to try, sound, and which of the mix's active channels
    ("prog", 2, "sound", "Level", "Volume", (50, 51), 0, 0),
    ("prog", 2, "sound", "Level", "Effect Bus", (2, 1), 0, 0),
    ("prog", 2, "sound", "Pitch", "Detune", (-5, -6), 0, 0),
    ("prog", 2, "sound", "Pitch", "Detune", (7, 8), 1, 0),
    ("prog", 2, "sound", "Pitch", "Semitone", (-12, -11), 0, 0),
    ("prog", 2, "sound", "Filter", "Frequency", (40, 41), 0, 0),
    ("prog", 2, "sound", "Amp Env", "Release", (60, 61), 0, 0),
    ("prog", 0, "global", "", "Master Pitch", (-1, -2), 0, 0),
    ("prog", 0, "global", "", "Master Pitch", (2, 3), 0, 0),
    ("mix", 1, "mix_channel", "Level", "Volume", (70, 71), 0, 1),
    ("mix", 1, "mix_channel", "Pitch", "Semitone", (-3, -4), 0, 0),
    ("mix", 2, "sound", "Level", "Volume", (30, 31), 0, 0),
]
EDIT_SOUNDS = {"prog": (1, 64), "mix": (0, 3)}


def edits(qs7: QS7, say=lambda t: None):
    """Change one setting at a time in temporary memory, check that it and nothing else moved, and undo it."""
    lines: list[str] = []
    return _guarded(qs7, lines, lambda: _edits(qs7, say, lines)), lines


def _edits(qs7: QS7, say, lines) -> bool:
    good, kind, base = True, None, None

    def result(ok: bool, text: str) -> None:
        nonlocal good
        good &= ok
        lines.append(f"  {'PASS' if ok else 'FAIL'}  {text}")
        say(lines[-1])

    for k, mode, table, section, name, values, sound, which in EDITS:
        if k != kind:
            kind, r = k, qs7.switch(k, *EDIT_SOUNDS[k])
            if not r.ok:
                raise LinkError(f"could not load {r.expected}. {r.note}")
            lines.append(f"On {r.name}:")
            base = qs7.snapshot(kind)
        slots = sorted(base.programs)
        slot = slots[min(which, len(slots) - 1)]
        channel = max(slot - 1, 0)
        if table == "global":
            f = c.global_field(name)
            where, now = "Global", c.signed(base.glob[f["byte"]])
        else:
            f = c.find_field(table, section, name)
            data, start = ((base.mix, c.CHANNEL_BITS[channel]) if table == "mix_channel"
                           else (base.programs[slot], c.SOUND_BITS[sound]))
            now = c.get(data, start + f["bit"], f["bits"]) + min(f["offset"], 0)
            where = " ".join(p for p in (f"Channel {slot}" if slot else "",
                                         f"Sound {sound + 1}" if table == "sound" else "", section) if p)
        value = values[0] if now != values[0] else values[1]
        want = c.shown_global(f, value & 0xFF) if table == "global" else c.shown(f, value - min(f["offset"], 0))
        qs7.link.send(c.edit_field(mode, f, value, sound, channel))
        qs7.sleep(0.05)
        seen = compare(base, qs7.snapshot(kind))
        hit = [x for x in seen if (x.where, x.name, x.new) == (where, name, want)]
        undone = bool(hit) and qs7.undo(hit[0], base) and not compare(base, qs7.snapshot(kind))
        moved = "; ".join(f"{x.where} {x.name} {x.old} to {x.new}" for x in seen) or "nothing moved"
        result(len(seen) == 1 and undone, f"{where} {name} to {want}: {moved}. {'Undone' if undone else 'NOT undone'}")
        if not undone:
            qs7.restore(base)
    for kind, choice in EDIT_SOUNDS.items():
        qs7.switch(kind, *choice)
        base = qs7.snapshot(kind)
        channel = max(min(base.programs) - 1, 0)
        for section, name, value in (("Level", "Volume", 21), ("Pitch", "Detune", -33)):
            qs7.link.send(c.edit_field(2, c.find_field("sound", section, name), value, channel=channel))
        qs7.sleep(0.05)
        moved, left = len(compare(base, qs7.snapshot(kind))), qs7.restore(base)
        result(moved == 2 and not left, f"Put everything back, {'program' if kind == 'prog' else 'mix'}: "
                                        f"{moved} changed, {len(left)} left over")
    return good
