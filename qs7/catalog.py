"""Plays sounds on the QS7 and records them. Each sound is only chosen, as a program change does: nothing is stored, and what was
on the QS7 is put back at the end. One line a sound in sounds.jsonl, so a run can be stopped and gone on with at any time.
The recordings are measured afterwards, so better words later need no new recordings."""
from __future__ import annotations

import datetime
import hashlib
import json
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from . import codec as c
from . import measure as measuring
from .files import replace_text
from .keyboard import QS7
from .library import GENMIDI, Sound
from .link import LinkError
from .measure import RATE, SPEEDS, W, _alike, _both, _middle, audioop, level, measure, together, words
from .recorder import RecorderError, load, save

BEFORE = .3                             # seconds of quiet before the note, to know the hiss
QUIET = -78.0                           # dB. Below it nothing sounds any more, the interface alone makes -89
WAIT = 60                               # quarter seconds to wait for the sound before to die
STRANGE = 5                             # so many sounds in a row without anything on one side or both: it is the cable
WHEEL = 1


@dataclass(frozen=True)
class Note:
    which: str
    key: int
    velocity: int = 100
    hold: float = 2.5
    tail: float = 3.0                   # at most this long after it
    wheel: bool = False                 # with the modulation wheel all the way up


def drum_keys(program: bytes) -> list[int]:
    """The keys with a drum on them, in all the drum layers that are on. Ten drums of 64 bits in a layer, from its ninth bit on."""
    keys = set()
    for start in c.SOUND_BITS:
        if c.get(program, start, 1) and c.get(program, start + 648, 1):
            for drum in range(start + 8, start + 648, 64):
                if c.get(program, drum + 11, 5):                                        # its volume
                    keys.update(range(c.get(program, drum + 45, 7), c.get(program, drum + 45, 7) + c.get(program, drum + 61, 2) + 1))
    return sorted(k for k in keys if k < 128)


def by_keys(sound: Sound) -> bool:
    """Is it something else on every key?"""
    sitars = sound.bank == GENMIDI and sound.number < 112       # and the seven after it: instruments among the effects
    return bool(drum_keys(sound.data)) or sound.kind in ("Drums/Perc", "Rhythm/FX") and not sitars


def notes_for(sound: Sound) -> list[Note]:
    if drums := drum_keys(sound.data):
        others = [k for k in (36, 48, 60, 72, 84) if k not in drums]                    # a layer besides the drums plays there
        return [Note(f"key {k:03}", k, hold=1.0, tail=4.0) for k in drums] + [Note(f"key {k:03}", k) for k in others]
    if by_keys(sound):
        return [Note("middle", 60, hold=6.0, tail=6.0), *(Note(f"key {k:03}", k, hold=4.0) for k in (36, 42, 48, 54, 66, 72, 78, 84)),
                Note("soft", 60, 40), Note("wheel", 60, wheel=True)]
    low, lower, middle, upper, high, top = (28, 34, 40, 46, 52, 64) if sound.kind == "Bass" else (36, 48, 60, 72, 84, 96)
    return [Note("middle", middle, hold=6.0, tail=8.0), Note("low", low), Note("high", high), Note("soft", middle, 40), Note("hard", middle, 127),
            Note("lower", lower, hold=2.0), Note("upper", upper, hold=2.0), Note("top", top, hold=2.0), Note("wheel", middle, wheel=True)]


def read(folder: Path) -> list[dict]:
    """What is there so far, each sound once. A line cut off half way counts as not there."""
    path, found = Path(folder) / "sounds.jsonl", {}
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
        try:
            record = json.loads(line)
            found[record["bank"], record["number"]] = record
        except (ValueError, KeyError, TypeError):
            pass
    return list(found.values())


def left(sounds: Iterable[Sound], folder: Path) -> list[Sound]:
    """What there is still to do. A sound that was played over noise is done once more."""
    done = {(r["bank"], r["number"]) for r in read(folder) if r.get("noisy") != 1}
    return [s for s in sounds if (s.bank, s.number) not in done]


def _measured(job: tuple[str, dict, bool, bool]) -> dict:
    path, note, pitched, wheel = job
    return measure(load(Path(path)), note["key"], BEFORE, BEFORE + note["hold"], pitched, wheel)


def measured(folder: Path, say: Callable[[str], None], workers: int | None = None) -> list[dict]:
    """The records with the numbers of every note as its "m". They are kept in measured.json, until the way of measuring changes."""
    folder, records = Path(folder), read(folder)
    path, method = folder / "measured.json", hashlib.sha1(Path(measuring.__file__).read_bytes()).hexdigest()
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        kept = kept["notes"] if kept["method"] == method else {}
    except (OSError, ValueError, KeyError):
        kept = {}
    todo = [(r, n) for r in records for n in r["notes"] if kept.get(n["file"], {}).get("at") != r["at"]]
    if todo:
        jobs = [(str(folder / n["file"]), n, not _keys(r), any(o["wheel"] and o["key"] == n["key"] for o in r["notes"])) for r, n in todo]
        with ProcessPoolExecutor(workers) as pool:
            for done, ((r, n), m) in enumerate(zip(todo, pool.map(_measured, jobs, chunksize=4)), 1):
                kept[n["file"]] = {"at": r["at"], "m": m}
                if done % 500 == 0 or done == len(todo):
                    say(f"{done} of {len(todo)} notes measured.")
        replace_text(path, json.dumps({"method": method, "notes": kept}))
    return [{**r, "notes": [{**n, "m": kept[n["file"]]["m"]} for n in r["notes"]]} for r in records]


def _keys(record: dict) -> bool:
    """by_keys for a record."""
    return by_keys(Sound(record["bank"], record["number"], record["name"], record["kind"], bytes.fromhex(record["program"])))


def judged(record: dict) -> dict:
    """What a measured sound is like: its group, what playing harder and the wheel do, and for every note its words."""
    notes, kit = record["notes"], bool(drum_keys(bytes.fromhex(record["program"])))
    heard = [n for n in notes if not n["m"].get("silent")]
    plain = [n for n in heard if n["velocity"] == 100 and not n["wheel"]]
    main = next((n for n in [*plain, *heard]), notes[0])
    if _keys(record) or not plain:
        sound, each = None, [words(n["m"]) for n in notes]
    else:
        sound = together([n["m"] for n in plain]) | {"apart": apart(record)}
        each = [words(n["m"], [o["m"] for o in plain if o["key"] != n["key"]], sound) for n in notes]
    return {"group": "Drum kit" if kit and heard else each[notes.index(main)]["group"], "main": notes.index(main), "words": each,
            "touch": touch(record), "wheel": wheel(record, sound["swing_hz"] if sound else 0)}


def _all_layers(record: dict) -> list[Callable[[str, str], int]]:
    """The layers of its sound that are on, each to be asked for its settings. A drum layer is none of them."""
    program, layers = bytes.fromhex(record["program"]), []
    for start in c.SOUND_BITS:
        def of(section: str, name: str, start: int = start) -> int:
            f = c.find_field("sound", section, name)
            return c.get(program, start + f["bit"], f["bits"]) + f["offset"]
        if of("Voice", "Sound Enable") and not of("Voice", "Sound Type"):
            layers.append(of)
    return layers


def _layers(record: dict, key: int) -> list[Callable[[str, str], int]]:
    """Those that play on this key and are not much quieter than the loudest."""
    layers = [of for of in _all_layers(record) if of("Amp/Range", "Low Limit") <= key <= of("Amp/Range", "High Limit")]
    loudest = max((of("Level", "Volume") for of in layers), default=0)
    return [of for of in layers if of("Level", "Volume") >= max(1, loudest / 2)]


def apart(record: dict) -> int:
    """How many cents two of its layers are tuned apart, if that is a detuning one can hear: set that way and measured on most keys.
    A step of the setting is half a cent, as measured on sounds of two plain waves. Under 8 cents nearly every sound has as much in itself."""
    plain = [n for n in record["notes"] if n["velocity"] == 100 and not n["wheel"]]
    wide = sorted(n["m"].get("wide_cents", 0) for n in plain)
    tunings = [(of("Pitch", "Semitone") % 12, of("Pitch", "Detune")) for of in _layers(record, plain[0]["key"])]
    most = max((abs(a - b) for x, a in tunings for y, b in tunings if x == y), default=0)
    return round(most / 2) if most >= 16 and wide[len(wide) // 2] >= 4 else 0


def touch(record: dict) -> str:
    """Does playing harder make it louder?"""
    peak = {n["which"]: n["m"].get("peak_db") for n in record["notes"]}
    if peak.get("middle") is None or peak.get("soft") is None:
        return ""
    more = peak["middle"] - peak["soft"]
    return "no" if more < 3 else "some" if more < 12 else "very"


def _routes(of: Callable[[str, str], int]) -> list[tuple[int, int]]:
    """What the wheel is sent to in a layer, by its number in the list of destinations, and how much. It may go by way of the tracking curve."""
    sources = (5, 23, 24) if of("Track Gen", "Input") == 5 else (5,)
    slots = [f"Mod {n}" for n in range(1, 7)]
    return [(of(slot, "Destination"), of(slot, "Level")) for slot in slots if of(slot, "Source") in sources and of(slot, "Level")]


def _on_wheel(of: Callable[[str, str], int]) -> dict:
    """What the wheel is set to change in a layer. vibrato: how often a second, or 0 if there is none that one can hear."""
    routes, lfos = _routes(of), {lfo: of(lfo, "Mod Wheel Depth") for lfo in ("Pitch LFO", "Filter LFO", "Amp LFO")}
    speed = of("Pitch LFO", "Speed") + sum(much for where, much in routes if where == 4)
    hz = max(speed / 12, .35 * speed - 10.5)                            # this and the cents as they were measured
    cents = lfos["Pitch LFO"] * 9 * abs(of("Pitch", "Pitch LFO Depth") / 99) ** 3
    deeper = cents >= 7 or any(where == 5 and much > 0 for where, much in routes)
    return {"vibrato": hz if deeper and hz > 2 else 0,
            "tremolo": abs(lfos["Amp LFO"] * of("Amp/Range", "Amp LFO Depth")) >= 1000 or any(where in (22, 23) for where, _ in routes),
            "pitch": any(abs(much) >= 20 for where, much in routes if where in (0, *range(7, 13), 31)),         # itself, its envelope, the glide
            "anything": bool(routes) or any(lfos.values()) or of("Filter", "Wheel Depth") != 0}


def wheel(record: dict, swing: float = 0) -> str | None:
    """What the modulation wheel does, by comparing the note with it up and the same key with it down, over the same seconds from the key on.
    swing: how often a second the sound goes from side to side. None: there is nothing to compare."""
    m = {n["which"]: n["m"] for n in record["notes"]}
    if "wheel" not in m or "middle" not in m:
        return None
    down, up = m["middle"], m["wheel"]
    key = next(n["key"] for n in record["notes"] if n["which"] == "wheel")
    others = [n["m"] for n in record["notes"] if n["key"] == key and n["which"] != "wheel"]
    if down.get("silent"):
        return "brings the sound in" if not up.get("silent") and all(o.get("silent") for o in others) else None
    if up.get("silent"):
        return "silent"
    (first, then, end), (up_first, up_then, up_end) = down["same_db"], up["same_db"]
    held, up_held = end - first, up_end - up_first                      # how far down it is after two seconds
    if up_held < min(-20, held - 12):
        return "dies away"

    def more(what: str, least: float, times: float = 2, against: Callable = max, but: float = 0) -> float:
        """How often a second it wavers in this with the wheel, or 0 if it does as much without it. against: the note without the wheel
        that wavers most, or the middle one of them. but: a speed that does not count."""
        now, plain = up.get("wavers", {}).get(what), [o["wavers"][what] for o in others if what in o.get("wavers", {})]
        if not now or not plain:
            return 0
        i = max((i for i, hz in enumerate(SPEEDS) if not but or abs(hz - but) > 1), key=now.__getitem__)
        was = against([max(p[max(0, i - 1):i + 2]) for p in plain])
        return SPEEDS[i] if now[i] >= max(least, times * was) else 0

    does, layers = [], [_on_wheel(of) for of in _layers(record, key)]
    wobbles = [w["vibrato"] for w in layers if w["vibrato"]]
    if not swing:                                                       # two notes of this key are enough to compare with
        alike = [_alike([o[f"{side}_hz"] for o in others if o.get(f"{side}_db", 0) >= 3]) for side in ("pan", "high_pan")]
        swing = next((speeds[0] for speeds in alike if len(speeds) > 1), 0)
    turns = more("sides", 5) or more("high_sides", 5) or not wobbles and more("pitch", 10)
    if any(abs(turns - hz) < .6 for hz in wobbles):                     # a vibrato goes from side to side a little too
        turns = 0
    pulse, up_pulse = down.get("pulse_db", 0), up.get("pulse_db", 0)
    faster = turns / swing if turns and swing else 1.0
    if faster < 1.6 and min(pulse, up_pulse) >= 5 and "life_ms" not in down:
        faster = up["pulse_hz"] / down["pulse_hz"]
    if not .6 < faster < 1.6:
        does.append("swings faster" if faster > 1 else "swings slower")
    elif more("sides", 8) and max(up["wavers"]["sides"]) > 2 * max(up["wavers"]["loud"]):
        does.append("swings side to side")
    elif any(w["tremolo"] for w in layers) and (more("loud", 2.5) or up_pulse >= max(5, *(o.get("pulse_db", 0) + 3 for o in others)) and up["pulse_hz"] >= 3):
        does.append("tremolo")
    moved = min((sum(abs(x - y) for x, y in zip(up["where"], o["where"])) / 200 for o in others if "where" in o and "where" in up), default=0)
    pitch = any(w["pitch"] for w in layers) and moved >= .2             # that much of the sound is somewhere else now
    turning = turns if "swings faster" in does else 0                   # a speaker bends the pitch too
    weak = more("pitch", 10, 1.6, _middle, turning)
    if pitch:
        does.append("changes the pitch")
    elif wobbles and (any(abs(weak - hz) < .8 for hz in wobbles) or more("pitch", 10, 2, _middle, turning)):
        does.append("vibrato")
    if not _keys(record) and down["attack_ms"] >= 125 and up["attack_ms"] < 50:
        does.append("starts at once")
    if not pitch and abs(up.get("same_bright_db", 0) - down.get("same_bright_db", 0)) >= 4 and "same_bright_db" in up and "same_bright_db" in down:
        does.append("brighter" if up["same_bright_db"] > down["same_bright_db"] else "darker")
    if held < min(-20, up_held - 12):
        does.append("rings longer")
    else:
        louder = [up_first - first, up_then - then]
        if abs(sum(louder)) >= 8 and min(map(abs, louder)) >= 3 and louder[0] * louder[1] > 0:
            does.append("louder" if louder[0] > 0 else "softer")
    set_to = moved >= .25 or any(_on_wheel(of)["anything"] for of in _all_layers(record))           # maybe on another key
    return ", ".join(does) or ("hard to tell" if set_to else "")


def _loudest(sound: bytes) -> tuple[float, float, float]:
    """The hiss before the note, and the loudest twentieth of a second of the left and the right side, in dB."""
    step, sides = RATE // 20 * W, (audioop.tomono(sound, W, 1, 0), audioop.tomono(sound, W, 0, 1))
    left, right = (max((level(s[i:i + step]) for i in range(0, len(s), step)), default=-200.0) for s in sides)
    ends = round((BEFORE - .05) * RATE) * W
    return round(_both(*(s[:ends] for s in sides)), 1), round(left, 1), round(right, 1)


def _one(qs7: QS7, source, sound: Sound, folder: Path) -> dict:
    channel, notes, noisy = qs7.setup.channel - 1, [], False
    for n in notes_for(sound):
        for _ in range(WAIT // 6 if noisy else WAIT):
            if level(source.record(.25)) < QUIET:
                break
        else:
            noisy = True
        def send(*message, first=0x90):
            return lambda: qs7.link.send(bytes([first | channel, *message]))
        released = BEFORE + n.hold
        events = [(BEFORE, send(n.key, n.velocity)), (released, send(n.key, 0, first=0x80))]
        if n.wheel:
            events += [(.05, send(WHEEL, 127, first=0xB0)), (released + n.tail + 9, send(WHEEL, 0, first=0xB0))]     # down when all is over
        heard = source.record(released + n.tail, events, [(BEFORE + 2.5, QUIET, 2.2), (released, QUIET, .6)])      # .6 bridges the gaps of an echo
        name = f"recordings/{sound.bank}-{sound.number:03d} {n.which}.wav"
        save(folder / name, heard)
        noise, *loud = _loudest(heard)
        notes.append({"which": n.which, "key": n.key, "velocity": n.velocity, "hold": n.hold, "wheel": n.wheel, "file": name,
                      "noise_db": noise, "loud_db": loud})
    return {"bank": sound.bank, "number": sound.number, "name": sound.name, "kind": sound.kind, "origin": sound.origin,
            "at": datetime.datetime.now().isoformat(timespec="seconds"), "input": source.name, "program": sound.data.hex(),
            **({"noisy": 1} if noisy else {}), "notes": notes}


def _strange(record: dict) -> bool:
    """Is nothing heard of it, on one side at least? Some sounds are like that, but not one after the other."""
    return any(all(n["loud_db"][side] < n["noise_db"] + 12 for n in record["notes"]) for side in (0, 1))


def run(qs7: QS7, source, sounds: Iterable[Sound], folder: Path, say: Callable[[str], None]) -> int:
    """Records what is not there yet. Returns how many sounds it added."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path, sounds = folder / "sounds.jsonl", list(sounds)
    todo, added, failed, strange = left(sounds, folder), 0, 0, []
    again = {(r["bank"], r["number"]) for r in read(folder)}
    if path.exists() and not path.read_bytes().endswith(b"\n"):
        with path.open("ab") as f:
            f.write(b"\n")

    def write(records: list[dict]) -> int:
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(r) + "\n" for r in records)
        return len(records)

    def hush() -> None:
        """The wheel down and no note sounding, whatever a run that was cut off left behind."""
        for controller in (WHEEL, 123):
            qs7.link.send(bytes([0xB0 | qs7.setup.channel - 1, controller, 0]))

    hush()
    before, started = qs7.snapshot("prog"), time.monotonic()
    try:
        for i, sound in enumerate(todo, 1):
            try:
                got = qs7.switch("prog", sound.bank, sound.number)
                if got.name != sound.name:
                    raise LinkError(f"The QS7 shows {got.name or 'nothing'}. {got.note}")
                record = _one(qs7, source, sound, folder)
            except (LinkError, RecorderError) as e:
                failed += 1
                say(f"{i} of {len(todo)}: {sound.name} left out. {e}")
                if failed == 3:
                    raise RecorderError(f"Three sounds in a row did not work, so this stopped. The last one: {e}") from e
                continue
            failed = 0
            if record.get("noisy") and (sound.bank, sound.number) in again:
                record["noisy"] = 2
            strange.append(record)
            if not _strange(record):
                added, strange = added + write(strange), []             # with those that came before it: they are like that
            if len(strange) == STRANGE:
                names = ", ".join(r["name"] for r in strange)
                raise RecorderError(f"Nothing comes in on one side or both, {STRANGE} sounds in a row: {names}. "
                                    "Look at the cables, the volume slider of the QS7 and the interface.")
            left_over = (time.monotonic() - started) / i * (len(todo) - i) / 60
            say(f"{i} of {len(todo)}: {sound.name}, {max(record['notes'][0]['loud_db']):.0f} dB{', noisy' if record.get('noisy') else ''}. "
                f"About {left_over:.0f} minutes left.")
    finally:
        hush()
        if changed := qs7.restore(before):
            say(f"{len(changed)} settings on the QS7 are not as they were before.")
    return added + write(strange)
