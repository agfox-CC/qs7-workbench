"""Practice mode without anything from a real QS7: 640 made-up sounds under the factory names, for the simulated QS7 and the
Library alike. The names, the waveforms and the places of the settings are facts from the manual. The settings themselves are our
own, chosen by what kind of sound it is, so there is something believable to look at, move and change."""
from __future__ import annotations

import functools
import pathlib
import random
import re
from dataclasses import dataclass

from . import codec as c
from .library import FAMILIES, GENMIDI, KINDS, WAVES, Library
from .words import LAYER

FROM = "the simulated QS7"
WAVE = {wave: (group, sample) for group, (_, waves) in enumerate(WAVES) for sample, wave in enumerate(waves, 1) if wave}
GROUPS = [name for name, _ in WAVES]


@dataclass(frozen=True)
class Recipe:
    """How a kind of sound is made. waves: for the first layer, unless the name says more. company: for the ones beside it."""
    waves: str
    company: str
    amp: tuple[int, int, int, int]              # attack, decay, sustain, release
    cutoff: tuple[int, int]                     # from, to
    sweep: int = 0                              # how much the filter envelope opens it
    also: str = ""                              # groups besides those of the waves that a word in the name may lead to
    mono: bool = False


STRUCK, HELD, PLUCKED, BOWED, BLOWN = (0, 74, 0, 28), (0, 99, 99, 6), (0, 62, 0, 32), (28, 99, 94, 42), (6, 70, 88, 16)
RECIPES = {
    "Piano": Recipe("GrndPianoL, DarkPno1 L, DarkPno2 L, BritePno1L, BritePno2L, SoftPianoL, VeloPianoL, TapPiano L",
                    "FM Tines, StringEnsm, Soft Oohs, M Pad", STRUCK, (62, 88), 12, "Chromatic"),
    "Chromatic": Recipe("Vibraphone, Glock, FMTblrBell, FMTublrSft, Xylophone, Ice Block", "Marimba Sf, Pure Sine, FM Tines, Additive 1",
                        PLUCKED, (58, 92), 20, "Ethnic"),
    "Organ": Recipe("Rock Organ, Perc Organ, FullDrwbr1, 3 Drawbars, 4 Drawbars, UpprDrwbrs", "16'Drawbar, 4' Drawbar, RotarySpkr, Percus 2nd",
                    HELD, (70, 95), 0, "Ethnic"),
    "Guitar": Recipe("SingleCoil, DoubleCoil, DCoil/Jazz, JazzGuitar, SteelStrng", "ElecHarmnc, MuteGuitar, NylonGuitr, StringEnsm",
                     PLUCKED, (60, 85), 15, "Ethnic"),
    "Bass": Recipe("StudioBass, Seq Bass, FatSynBass, TranceBas1, FunkSynBs1, FilterBass, FM Bass", "Mini Saw, Pure Sine, Soft Rez, Stik Bass",
                   (0, 66, 45, 12), (30, 62), 38, mono=True),
    "Strings": Recipe("StringEnsm, TapeStrngs, StringAttk", "SoloString, X Pad, VocalOohs, Saw Fltr 4", BOWED, (55, 80), 10, "Voice, Percus"),
    "Brass": Recipe("Pop Brass, AttakBrass, ClasclBras", "Trombone, Bari Horn, Saw Fltr 3, FrenchHorn", (9, 72, 84, 14), (45, 72), 30),
    "Winds": Recipe("Flute, Clarinet, Alto Sax, BrthyTenor, PanPipe Md", "BottleBlow, FiltrNoise, Flute Wave, SopranoSax", BLOWN, (58, 84), 14,
                    "Voice, Ethnic"),
    "Synth 1": Recipe("J Pad, M Pad, X Pad, Velo Pad 1, AnalogSqr1, SyncLead 1", "Soft Ahhs, Mini Saw, Digital 1, StringEnsm",
                      (22, 85, 80, 48), (38, 74), 28, "Voice, Wave"),
    "Synth 2": Recipe("X Pad, Velo Pad 2, Soft Chirp, Chirp Rez1, Saw Fltr 2", "Additive 2, Spectral, Notch Saw, Ahhs Wave",
                      (40, 90, 78, 60), (35, 70), 34, "Voice"),
    "Synth 3": Recipe("AnalogSqr2, SyncLead 2, AcidSweep1, Hard Sync, 50% Pulse", "MiniSquare, Velo Saw 1, 20% Pulse, Soft Rez",
                      (2, 60, 82, 18), (45, 82), 25, "Voice", mono=True),
    "Rhythm/FX": Recipe("WhiteNoise, NoiseLoop1, Science 1, AcidSweep3, Crickets, Metal Wave", "Ring Mod, Rain Noise, Inharmonc1, Quack Rez2",
                        (12, 80, 60, 66), (40, 90), 40, "Ethnic, Percus"),
    "Drums/Perc": Recipe("Taiko Drum, Djembe Hi, Timbale, Conga Hit1", "Shaker Hi, Clap Rap, Cowbell, WhiteNoise", (0, 48, 0, 30), (60, 95), 10,
                         "Drums, Ethnic"),
}
HEARD_IN_NAMES = (      # parts of names that say which waveform. The first one that fits the kind counts
    ("wurl|whirl", "VeloWurly1"), ("toy", "Toy Pno L"), (r"roa?d|suitc|^ep|e pno|e\.piano|rayz", "VeloRoads1"), ("fm |tine", "FM Tines"),
    ("harps|sebast", "Harpsicord"), ("clav", "Clavinet"), ("vibe", "Vibraphone"), ("bell", "FMTblrBell"), ("marim", "Marimba Hd"),
    ("pipe|church|toccata|mass|commun|full rank|reed", "ChurchOrgn"), ("ac?crd|acrd", "Accordian"), ("harmnca|hrmnca", "Harmonica"),
    ("surf|combo", "60's Combo"), ("nylon", "NylonGuitr"), ("mute|chug|chunk", "MuteGuitar"),
    ("dist|fuzz|hard|drive|feedb", "PwrHrmVel1"), ("harmoni", "ElecHarmnc"), ("mando", "MandlnTrem"), ("spamis", "Shamisen"),
    ("dulc", "DulcimrVel"), ("upright|acoust", "AcousBass1"), ("fret", "Fretless"), ("slap", "Slap Bass"), ("pick", "JazzPicked"),
    ("finger", "JazzFingrd"), ("contra", "Contrabass"), ("violin|fiddle", "SoloViolin"), ("viola", "Solo Viola"), ("cello", "Solo Cello"),
    ("pizz|pitz", "Pizz Sectn"), ("harp", "Harp"), ("ahh|choir|aaz", "VocalAhhs"), ("ooh|vox|voi|ooz", "VocalOohs"),
    ("tron|tape", "TapeStrngs"), ("bone|tromb", "Trombone"), ("mute|mtd", "HarmonMute"), ("tru?mpe?t|trpt", "Trumpet"),
    ("horn", "FrenchHorn"), ("bari", "Bari Sax"), ("tenor", "BrthyTenor"), ("sopr|sprno", "SopranoSax"), ("sax|alto", "Alto Sax"),
    ("bas+oon", "Bassoon"), ("flut|piccolo|recorder|ocarina", "Flute"), ("englsh", "EnglishHrn"), ("whist", "Whistle"),
    ("blow", "BottleBlow"), ("tri", "Mini Tri"), ("square|sqr", "AnalogSqr1"), ("saw", "Mini Saw"), ("sync", "Hard Sync"),
    ("steel ?dr", "Steel Drum"), ("agogo", "Agogo"), ("tom", "Hi Tom"), ("cymb", "Crash Cym"), ("timpa", "Timpani"),
    ("rain", "Rain Noise"),
)
NOT_KITS = "hit|stick"
# a kit: the key, how many more keys above it play it too, the group and number of the sample, volume, pan, decay, and what mutes what
KIT = ((35, 0, 0, 4, 29, 3, 60, 0), (36, 0, 0, 1, 31, 3, 60, 0), (37, 0, 1, 9, 24, 2, 50, 0), (38, 0, 1, 1, 30, 3, 62, 0), (39, 0, 4, 7, 25, 4, 55, 0),
       (40, 0, 1, 5, 29, 3, 60, 0), (41, 1, 2, 4, 27, 5, 70, 0), (43, 0, 2, 3, 27, 5, 70, 0), (45, 0, 2, 2, 27, 4, 68, 0), (47, 1, 2, 1, 27, 2, 66, 0),
       (42, 0, 3, 1, 26, 4, 40, 1), (44, 0, 3, 4, 24, 4, 38, 1), (46, 0, 3, 3, 26, 4, 72, 1), (49, 0, 3, 9, 27, 1, 90, 0), (51, 0, 3, 7, 25, 5, 85, 0),
       (53, 0, 3, 8, 24, 5, 80, 0), (54, 0, 4, 30, 22, 2, 45, 0), (56, 0, 4, 18, 22, 4, 45, 0), (57, 0, 3, 11, 26, 5, 90, 0), (70, 0, 4, 28, 20, 2, 40, 0))
KIT_BITS = (0, 4, 11, 16, 29, 45, 52, 59, 61)       # group, number, volume, pan, pitch, key, decay, mute group, more keys

BASE = {key: -min(f["offset"], 0) for key, f in LAYER.items()} | {
    "Level/Pan": 3, "Pitch/Pitch Wheel Range": 2, "Pitch/Keyboard Mode": 1, "Amp/Range/High Limit": 127, "Amp Env/Level": 99,
    "Filter Env/Level": 99, "Pitch Env/Level": 99, "Pitch LFO/Speed": 58, "Filter LFO/Speed": 40, "Amp LFO/Speed": 50,
    "Pitch LFO/Mod Wheel Depth": 114, "Filter/Keyboard Track": 1, **{f"Track Gen/Point {i}": 10 * i for i in range(11)}}


def _layer(**settings: int) -> int:
    values = BASE | settings
    return sum(values[key] << f["bit"] for key, f in LAYER.items())


def _wave(name: str, recipe: Recipe, dice: random.Random) -> str:
    """The waveform the name speaks of, or else one that fits the kind."""
    waves = recipe.waves.split(", ")
    groups = {WAVE[w][0] for w in waves} | {GROUPS.index(g) for g in recipe.also.split(", ") if g}
    low = name.lower()
    told = [w for pattern, w in HEARD_IN_NAMES if WAVE[w][0] in groups and re.search(pattern, low)]
    for w, (group, _) in WAVE.items() if not told else ():      # a sound may simply be called like its waveform
        start = re.sub(r"[^a-z]", "", w.lower())[:6]
        if group in groups and len(start) > 3 and start in low.replace(" ", ""):
            told.append(w)
    return told[0] if told else dice.choice(waves)


def _instrument(name: str, kind: str, dice: random.Random) -> list[int]:
    """One to three layers: the waveform itself, its other side if there is one, and now and then something beside it."""
    recipe = RECIPES[kind]
    first = _wave(name, recipe, dice)
    other = first[:-1] + "R" if first.endswith("L") and first[:-1] + "R" in WAVE else ""
    beside = dice.choice(recipe.company.split(", ")) if dice.random() < .55 else ""
    near = lambda value, by: max(0, min(99, value + dice.randint(-by, by))) if value else 0
    amp, cutoff, sweep = [near(v, 7) for v in recipe.amp], dice.randint(*recipe.cutoff), near(recipe.sweep, 10)
    detune = dice.randint(3, 9)

    def layer(wave: str, volume: int, pan: int, **more: int) -> int:
        group, sample = WAVE[wave]
        return _layer(**({"Voice/Sound Enable": 1, "Voice/Sample Group": group, "Voice/Sample": sample, "Level/Volume": volume, "Level/Pan": pan,
                          "Level/Effect Level": 35 + dice.randint(0, 25), "Filter/Frequency": cutoff, "Filter/Velocity": 99 + dice.randint(5, 30),
                          "Filter/Filter Envelope Depth": 99 + sweep, "Pitch/Keyboard Mode": 0 if recipe.mono else 1,
                          "Pitch/Portamento Rate": dice.choice((0, 0, 30)) if recipe.mono else 0,
                          **dict(zip(("Amp Env/Attack", "Amp Env/Decay", "Amp Env/Sustain", "Amp Env/Release"), amp)),
                          **dict(zip(("Filter Env/Attack", "Filter Env/Decay", "Filter Env/Sustain", "Filter Env/Release"),
                                     (amp[0] // 2, near(55, 15), near(40, 20), amp[3])))} | more))

    out = [layer(first, near(88, 5), 1 if other else 3)]
    if other:
        out.append(layer(other, near(88, 5), 5))
    if beside:
        out.append(layer(beside, near(58, 8), dice.choice((2, 3, 4)), **{"Pitch/Detune": 99 + detune, "Filter/Frequency": near(cutoff, 12)}))
    elif not other and dice.random() < .6:      # the same once more, a little out of tune
        out.append(layer(first, near(70, 6), 4, **{"Pitch/Detune": 99 - detune}))
    return out


def _kit(dice: random.Random) -> list[int]:
    """Twenty drums in two layers, on the keys where drummers look for them."""
    out = []
    for half in (KIT[:10], KIT[10:]):
        layer = 1 | 1 << 648
        for i, (key, more, group, sample, volume, pan, decay, mute) in enumerate(half):
            values = group, sample + dice.randint(0, 2), volume, pan, 48 + dice.randint(-4, 4), key, decay + dice.randint(-8, 8), mute, more
            layer |= sum(value << bit for value, bit in zip(values, KIT_BITS)) << 8 + 64 * i
        out.append(layer)
    return out


def _program(bank: int, number: int, name: str) -> bytes:
    kind = FAMILIES[number // 8] if bank == GENMIDI else KINDS[number // 10]
    dice = random.Random(f"{bank}/{number} {name}")
    kit = kind == "Drums/Perc" and bank != GENMIDI and not re.search(NOT_KITS, name.lower())
    layers = _kit(dice) if kit else _instrument(name, kind, dice)
    layers += [_layer()] * (4 - len(layers))
    sound = sum(layer << start for layer, start in zip(layers, c.SOUND_BITS))
    named = int.from_bytes(c.put_name(bytes(c.DATA_SIZE[c.EDIT_PROGRAM]), c.PROGRAM_NAME_BIT, name), "little")
    return (named | sound).to_bytes(c.DATA_SIZE[c.EDIT_PROGRAM], "little")


@functools.cache
def sounds() -> tuple[bytes, ...]:
    """The User bank, then banks 1 to 4, 128 each. For SimPort(stored=...) and the Library."""
    return tuple(_program(bank, n, name.rstrip()) for bank, title in enumerate(c.BANKS) for n, name in enumerate(c.FACTORY[title]))


def library(root: pathlib.Path) -> Library:
    lib = Library.of(root, sounds()[128:])
    lib.use_user_bank(sounds()[:128], FROM)
    return lib
