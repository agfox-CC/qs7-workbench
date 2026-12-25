"""Plain names and values for every setting of a part and of the layers inside its sound.

layer is None for the part's own settings, or 0 to 3. Numbers are the ones the QS7 stores.
"""
from __future__ import annotations

import re

from . import codec as c
from .library import WAVES

OWN = "sound's own"     # the part leaves this to its sound

PART_LABELS = {
    "Program/Number": "Program number", "Program/Bank": "Bank",
    "Level/Enable": "On or off", "Level/Volume": "Volume", "Level/Pan": "Pan", "Level/Output": "Output",
    "Level/Effect Level": "Effect send", "Level/Effect Bus": "Effect bus",
    "Pitch/Octave": "Octave", "Pitch/Semitone": "Half steps",
    "Range/Low Limit": "Lowest key", "Range/High Limit": "Highest key",
    "Keyboard/MIDI/MIDI In": "Played by computer", "Keyboard/MIDI/Keyboard": "Played by QS7 keys",
    "Keyboard/MIDI/MIDI Out": "Keys sent to computer",
    "Controllers/Wheels": "Wheels", "Controllers/Aftertouch": "Aftertouch",
    "Controllers/Sustain Pedal": "Sustain pedal", "Controllers/Sliders and Pedals": "Sliders and pedals",
}
LAYER_LABELS = {
    "Voice/Sound Type": "Kind of layer", "Voice/Sample Group": "Waveform group", "Voice/Sample": "Waveform",
    "Voice/Sound Enable": "On or off",
    "Level/Volume": "Volume", "Level/Pan": "Pan", "Level/Output": "Output",
    "Level/Effect Level": "Effect send", "Level/Effect Bus": "Effect bus",
    "Pitch/Semitone": "Half steps", "Pitch/Detune": "Fine tune", "Pitch/Detune Type": "Fine tune type",
    "Pitch/Pitch Wheel Range": "Pitch wheel range", "Pitch/Aftertouch Depth": "Aftertouch to pitch",
    "Pitch/Pitch LFO Depth": "Pitch wobble amount", "Pitch/Pitch Envelope Depth": "Pitch envelope amount",
    "Pitch/Portamento Curve": "Glide curve", "Pitch/Portamento Rate": "Glide time", "Pitch/Keyboard Mode": "Keyboard mode",
    "Filter/Frequency": "Filter cutoff", "Filter/Keyboard Track": "Filter follows the keys",
    "Filter/Velocity": "Velocity to filter", "Filter/Wheel Depth": "Mod wheel to filter",
    "Filter/Aftertouch Depth": "Aftertouch to filter", "Filter/Filter LFO Depth": "Filter wobble amount",
    "Filter/Filter Envelope Depth": "Filter envelope amount",
    "Amp/Range/Velocity Curve": "Velocity curve", "Amp/Range/Aftertouch Depth": "Aftertouch to volume",
    "Amp/Range/Amp LFO Depth": "Volume wobble amount", "Amp/Range/Low Limit": "Lowest key",
    "Amp/Range/High Limit": "Highest key", "Amp/Range/Sound Overlap": "Overlap",
    "Track Gen/Input": "Tracking source", **{f"Track Gen/Point {i}": f"Tracking point {i}" for i in range(11)},
}
for _qs7, _his in ("Pitch", "Pitch"), ("Filter", "Filter"), ("Amp", "Volume"):
    for _name, _words in (("Wave", "shape"), ("Speed", "speed"), ("Delay", "delay"), ("Trigger", "trigger"), ("Level", "level"),
                          ("Mod Wheel Depth", "from mod wheel"), ("Aftertouch Depth", "from aftertouch")):
        LAYER_LABELS[f"{_qs7} LFO/{_name}"] = f"{_his} wobble {_words}"
    for _name in ("Attack", "Decay", "Sustain", "Release", "Delay", "Sustain Decay", "Trigger", "Time Tracking", "Sustain Pedal", "Level"):
        LAYER_LABELS[f"{_qs7} Env/{_name}"] = f"{_his} envelope {_name.lower()}"
    LAYER_LABELS[f"{_qs7} Env/Velocity Mod"] = f"{_his} envelope from velocity"
for _i in range(1, 7):
    for _name, _words in (("Source", "source"), ("Destination", "destination"), ("Level", "amount"),
                          ("Gate", "gate"), ("Gate/Quantize", "gate or half steps")):
        LAYER_LABELS[f"Mod {_i}/{_name}"] = f"Modulation {_i} {_words}"

# from the manual, see the end of PROTOCOL.md. Their order is assumed to be the numbering
DESTINATIONS = ("Pitch", "Filter cutoff", "Volume", "Effect send",
                *(f"{which} {what}" for which in ("Pitch", "Filter", "Volume")
                  for what in ("wobble speed", "wobble level", "wobble delay", "envelope delay", "envelope attack", "envelope decay",
                               "envelope sustain decay", "envelope release", "envelope level")), "Glide time")
# the QS7 says Trackgen for a curve that runs smoothly from point to point, and Steptrack for one that jumps
SOURCES = {"Note #": "Key played", "Release Vel": "Release velocity", "Poly Pressure": "Poly pressure", "Mod Wheel": "Mod wheel",
           "Pitch Wheel": "Pitch wheel", "MIDI Volume": "MIDI volume", "Sustain Pedal": "Sustain pedal",
           "Tracking Gen": "Tracking curve", "Step Track": "Tracking steps",
           **{f"{qs7} {short}": f"{his} {word}" for qs7, his in (("Pitch", "Pitch"), ("Filter", "Filter"), ("Amp", "Volume"))
              for short, word in (("LFO", "wobble"), ("Env", "envelope"))}}
NAMES = {
    "Program/Bank": (*c.BANKS, *(f"Card bank {n}" for n in range(5, 16))),
    "Voice/Sample Group": (*(name for name, _ in WAVES), *(f"Group {n}" for n in range(len(WAVES), 64))),
    "Voice/Sample": ("Off", *(f"Sample {n}" for n in range(1, 128))),
    "Pitch/Keyboard Mode": ("Mono", "Poly", "1-Pitch", "1-PMono"),
    "Pitch/Portamento Curve": ("Exponential", "Linear", "1 Speed"),
    "Amp/Range/Velocity Curve": ("Linear", *(f"Curve {n}" for n in range(2, 14))),
    **{f"Mod {i}/Destination": DESTINATIONS for i in range(1, 7)},
    **{key: tuple(SOURCES.get(name, name) for name in c.find_field("sound", *key.split("/"))["labels"])
       for key in ("Track Gen/Input", *(f"Mod {i}/Source" for i in range(1, 7)))},
}
PLAIN = str.maketrans({"\N{MINUS SIGN}": "-", "\N{EN DASH}": "-", "\N{RIGHT SINGLE QUOTATION MARK}": "'",
                       "\N{MUSIC SHARP SIGN}": "#", "\N{MUSIC FLAT SIGN}": "b"})

PART = {f"{f['section']}/{f['name']}": f for f in c.LAYOUT["mix_channel"]}
LAYER = {f"{f['section']}/{f['name']}": f for f in c.LAYOUT["sound"]}


def field(layer: int | None, key: str) -> dict:
    return (PART if layer is None else LAYER)[key]


def keys(layer: int | None) -> list[str]:
    return list(PART if layer is None else LAYER)


def label(layer: int | None, key: str) -> str:
    return (PART_LABELS if layer is None else LAYER_LABELS)[key]


def note(n: int) -> str:
    return f"{c.NOTE[n % 12]}{n // 12 - 2}"


def text(layer: int | None, key: str, raw: int) -> str:
    """A setting's value in words. A waveform needs its group too, see library.wave_name."""
    f = field(layer, key)
    if f["labels"] == "note":
        return note(raw)
    names = NAMES.get(key) or f["labels"] or ()
    name = names[raw] if raw < len(names) else None
    if name == "PROG":
        name = OWN if layer is None else None
    value = raw + f["offset"]
    return name or (f"+{value}" if f["offset"] < 0 < value else str(value))


def parse(layer: int | None, key: str, typed: str) -> int | None:
    """What he typed as a legal stored number, or None. The start of a name is enough if only one fits."""
    f = field(layer, key)
    typed = " ".join(typed.translate(PLAIN).casefold().split())
    if f["labels"] == "note":
        return _note_number(typed)
    shown = [text(layer, key, raw).casefold() for raw in range(f["max"] + 1)]
    if number := re.fullmatch(r"([+-]?) ?([0-9]{1,4})", typed):
        value = str(int(number[1] + number[2]))
        return next((raw for raw, name in enumerate(shown) if name.lstrip("+") == value), None)
    if not re.search("[a-z<>]", typed):
        return None
    same = [raw for raw, name in enumerate(shown) if name.replace(" ", "") == typed.replace(" ", "")]
    fits = same or [raw for raw, name in enumerate(shown) if f" {typed}" in f" {name}"]
    return fits[0] if len(fits) == 1 else None


def _note_number(typed: str) -> int | None:
    """C3, c#3 or Db3."""
    m = re.fullmatch(r"([a-g])([#b]?) ?(-?[0-9])", typed)
    if not m:
        return None
    n = c.NOTE.index(m[1].upper()) + {"#": 1, "b": -1, "": 0}[m[2]] + 12 * (int(m[3]) + 2)
    return n if 0 <= n <= 127 else None


def low(layer: int | None, key: str) -> int:
    """The shown number of the lowest value."""
    return field(layer, key)["offset"]


def high(layer: int | None, key: str) -> int:
    f = field(layer, key)
    return f["offset"] + f["max"]
