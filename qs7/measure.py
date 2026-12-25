"""What a recording of one note is like: numbers first, then his words. The method and the limits between the words come from the sound
catalog of another keyboard, so both catalogs mean the same by the same word. A recording is 32 bit, 48 kHz, left and right."""
from __future__ import annotations

import array
import cmath
import functools
import math
import operator
import warnings
from typing import Sequence

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop                      # in Python until 3.12, which this project stays on

RATE = 48000
W = 4                                   # bytes of one number
STEP = .01                              # seconds of one point of the level curve
SILENT = -190.0
PITCH_RATE = 12000
JUDGED = 4.0                            # seconds a key is held that the words are made of. The words were settled by ear on notes that long
SAME = 2.4                              # seconds from the key on in which two notes of a sound are compared, however long each is held
SPEEDS = [n / 2 for n in range(6, 19)]  # times a second that the wheel makes a sound waver
THIRDS = [15 * 2 ** (n / 3) for n in range(26)]         # Hz: steps of a third of an octave, to see where the sound is
PARTS = (.25, .5, .75, 1, 1.25, 1.5, 2, 3, 4, 5, 6)      # of the key's own pitch, to find the octave


def level(b: bytes) -> float:
    r = audioop.rms(b, W) if len(b) >= W else 0
    return 20 * math.log10(r / 2 ** 31) if r > 0 else SILENT


def _both(left: bytes, right: bytes) -> float:
    """How loud two sides are together, whether or not they would cancel if added."""
    power = (10 ** (level(left) / 10) + 10 ** (level(right) / 10)) / 2
    return max(SILENT, 10 * math.log10(power))


def _bright(sides: Sequence[bytes], hiss: tuple[float, float]) -> tuple[float, bool]:
    """How strong the high part is: what changes from one number to the next, against the whole. hiss: the power of both in the quiet
    before the note, which is taken out. False: the high part is not more than the hiss, so it is that at most."""
    whole, high = (now - then for now, then in zip(_powers(sides), hiss))
    most = max(high, .5 * hiss[1])
    return 10 * math.log10(max(most, 1e-30) / max(whole, 1e-30)), high > .5 * hiss[1]


def _powers(sides: Sequence[bytes]) -> tuple[float, float]:
    """The whole and the high part, the two sides together."""
    low = [audioop.mul(b, W, .5) for b in sides]
    high = [audioop.add(b[W:], audioop.mul(b[:-W], W, -1), W) for b in low]
    return sum(10 ** (level(b) / 10) for b in low), sum(10 ** (level(b) / 10) for b in high)


def _middle(x: Sequence[float]) -> float:
    return sorted(x)[len(x) // 2]


def _rest(x: Sequence[float], wide: int) -> list[float]:
    """x without its slow way: what each point has over the average of so many before and after it."""
    n, sums = len(x), [0.0]
    for v in x:
        sums.append(sums[-1] + v)
    rest = []
    for i, v in enumerate(x):
        w = min(wide, i, n - 1 - i)
        rest.append(v - (sums[i + w + 1] - sums[i - w]) / (2 * w + 1))
    return rest


def _pulse(curve: list[float], slowest: float = .8, wide: float = .5) -> tuple[float, float]:
    """The speed and the depth in dB of a movement that comes back regularly, in a level curve of STEP. (0, 0) without one.
    wide: seconds before and after a point that the slow way of the sound is taken from."""
    x = [10 * math.log10(sum(10 ** (v / 10) for v in curve[i:i + 4]) / 4) for i in range(len(curve) - 3)]     # low notes ripple in less
    n = len(x)
    if n < 120:
        return 0.0, 0.0
    rest = _rest(x, min(round(wide / STEP), int(n / 2.4)))
    power = sum(v * v for v in rest) / n
    if power < .5:
        return 0.0, 0.0

    def share(hz: float) -> float:
        return abs(sum(v * cmath.exp(-2j * math.pi * hz * STEP * i) for i, v in enumerate(rest)) * 2 / n) ** 2 / 2 / power

    there, step = _spectrum(rest + [0.0] * (2048 - n), 1 / STEP)
    best = round(max(range(math.ceil(slowest / step), int(12 / step)), key=lambda i: abs(there[i])) * step, 1)
    if share(best) + share(2 * best) + share(3 * best) < .5:
        return 0.0, 0.0
    return best, round(2 * math.sqrt(2 * power), 1)


@functools.lru_cache(8)
def _turning(n: int, step: float) -> list[list[complex]]:
    """For each of SPEEDS what n points are multiplied with to see how much of it is in them."""
    fade = [.5 - .5 * math.cos(2 * math.pi * i / n) for i in range(n)]
    return [[w * cmath.exp(-2j * math.pi * hz * step * i) for i, w in enumerate(fade)] for hz in SPEEDS]


def _sways(x: Sequence[float], step: float) -> list[float]:
    """How far x goes up and down at each of SPEEDS. step: seconds from one point to the next."""
    rest = _rest(x, round(.5 / step))
    return [round(abs(sum(map(operator.mul, rest, turning))) * 8 / len(x), 1) for turning in _turning(len(x), step)]


@functools.lru_cache(None)
def _turns(n: int) -> list[complex]:
    return [cmath.exp(-2j * math.pi * i / n) for i in range(n // 2)]


def _fourier(x: list) -> list[complex]:
    """The parts of x by frequency, x being a power of two long."""
    n = len(x)
    if n == 2:
        return [x[0] + x[1], x[0] - x[1]]
    even, odd = _fourier(x[::2]), [t * v for t, v in zip(_turns(n), _fourier(x[1::2]))]
    return [a + b for a, b in zip(even, odd)] + [a - b for a, b in zip(even, odd)]


def _spectrum(x: list[float], rate: float = PITCH_RATE) -> tuple[list[complex], float]:
    """What of every frequency is in it, and how far apart they are. Two numbers go in as one, which takes half the time."""
    size = 2 ** math.ceil(math.log2(len(x)))
    x = x + [0.0] * (size - len(x))
    half = _fourier([complex(a, b) for a, b in zip(x[::2], x[1::2])])
    both = zip(half[1:], half[:0:-1], _turns(size)[1:])
    return [0j] + [(a + b.conjugate()) / 2 - .5j * t * (a - b.conjugate()) for a, b, t in both], rate / size


def _around(f: float, cents: float, step: float) -> range:
    return range(math.ceil(f * 2 ** (-cents / 1200) / step), int(f * 2 ** (cents / 1200) / step) + 1)


def _heard(side: bytes) -> tuple[list[complex], list[float], float, int]:
    """The frequencies in it, the power of each, how far apart they are, and how many numbers they are from."""
    x = array.array("i", audioop.ratecv(side, W, 1, RATE, PITCH_RATE, None)[0])
    n = len(x)
    there, step = _spectrum([v / 2 ** 31 * (.5 - .5 * math.cos(2 * math.pi * i / n)) for i, v in enumerate(x)])
    return there, [v.real * v.real + v.imag * v.imag for v in there], step, n


def _octaves(power: list[float], step: float, note: int) -> list[int]:
    """How strong the lower and higher octaves of the key's pitch and the parts between are."""
    home, top = 440 * 2 ** ((note - 69) / 12), max(power[round(12 / step):round(5500 / step)]) or 1

    def part(k: float) -> float:
        """The k-fold of the key's own pitch, a little sharp or flat too."""
        return max((power[i] for i in _around(home * k, 35, step)), default=0.0) if 12 < home * k < 5500 else 0.0

    return [round(10 * math.log10(max(part(k) / top, 1e-12))) for k in PARTS]


def _wide(power: list[float], step: float, n: int, hiss: float) -> float | None:
    """How wide the pitch is, in cents, at the strongest part where one can see it, low parts being too close together for it."""
    best = max(range(round(300 / step), round(2500 / step)), key=power.__getitem__)
    if power[best] <= 15 * hiss * n:                                    # not well over what the hiss has there
        return None
    near = [(1200 * math.log2(i / best), power[i]) for i in _around(best * step, 45, step)]
    whole = sum(v for _, v in near)
    mid = sum(c * v for c, v in near) / whole
    plain = 1200 / math.log(2) / 3 ** .5 * PITCH_RATE / n / (best * step)                       # what a pure tone gets
    return round(math.sqrt(max(0.0, sum((c - mid) ** 2 * v for c, v in near) / whole - plain ** 2)), 1)


def _wavers(there: list[complex], power: list[float], step: float, n: int, hiss: float) -> list[float]:
    """How many cents the pitch goes up and down at each of SPEEDS. Each of the strongest parts is followed on its own: a vibrato is in all
    of them at one speed. Two voices a little apart beat in each at another one, so what most of them do not have does not count."""
    rest, first, ways = power[round(100 / step):round(3000 / step)], round(100 / step), []
    enough, points = max(15 * hiss * n, .003 * max(rest)), 256
    while len(ways) < 4 and max(rest) > enough:
        best = rest.index(max(rest)) + first
        reach = round(max(14, min(40, .045 * best * step)) / step)
        way = _fourier([there[best + i].conjugate() if i <= reach else there[best + i - points].conjugate() if points - i <= reach else 0j
                        for i in range(points)])[:round(n * points * step / PITCH_RATE)]        # the way of this part alone, in so many points
        apart = 1 / step / points
        turned = [cmath.phase(a * b.conjugate()) / (2 * math.pi * apart * best * step) for a, b in zip(way, way[1:])]
        cut = len(turned) // 10
        ways.append(_sways([max(-150.0, min(150.0, 1731 * v)) for v in turned[cut:-cut]], apart))
        near = round(35 / step)
        for i in range(max(0, best - first - near), min(len(rest), best - first + near + 1)):
            rest[i] = 0.0
    return [sorted(column)[(len(ways) - 1) // 2] for column in zip(*ways)]


def measure(sound: bytes, note: int, pressed: float, released: float, pitched: bool = True, wheel: bool = False) -> dict:
    """pressed and released are seconds in the recording. One that ends before the release ended because the sound had died.
    pitched: the key has to do with the pitch. wheel: it is one of the notes that show what the wheel does."""
    left, right = audioop.tomono(sound, W, 1, 0), audioop.tomono(sound, W, 0, 1)
    size = int(STEP * RATE) * W
    levels = [[level(side[i:i + size]) for i in range(0, len(side) - size + 1, size)] for side in (left, right)]
    curve = [max(SILENT, 10 * math.log10((10 ** (a / 10) + 10 ** (b / 10)) / 2)) for a, b in zip(*levels)]
    first = round((pressed - .02) / STEP)
    noise = _middle(curve[:max(1, first)])
    out: dict = {"noise_db": round(noise, 1), "sample_db": round(20 * math.log10(max(1, audioop.max(sound, W)) / 2 ** 31), 1)}
    off = min(round(released / STEP), len(curve))
    on = next((i for i in range(first, len(curve)) if curve[i] > max(noise + 12, -78)), None)
    if on is None:
        return {**out, "silent": True}
    off = max(off, on + 10)

    def part(b: bytes, a: float, z: float) -> bytes:
        return b[int(a * RATE) * W:int(z * RATE) * W]

    def sides(a: float, z: float) -> list[bytes]:
        return [part(left, a, z), part(right, a, z)]

    def loud(a: float, z: float) -> float:
        return _both(*sides(a, z))

    start, held = on * STEP, min(released - pressed, JUDGED)
    end = max(start + .1, min(off * STEP, len(curve) * STEP, pressed + held))
    held_curve = curve[on:min(off, len(curve))]
    judged = held_curve[:max(10, round((pressed + held) / STEP) - on)]
    peak = max(judged)
    top = judged.index(peak)
    last = max(i for i, v in enumerate(held_curve) if v > peak - 20)        # after it, it never comes back up while the key is held
    alive = held_curve[:last + 1]
    settled, later = _middle(alive[:100]), _middle(alive[:len(judged)])     # one high moment later on is not when it began
    settled = max(later if later > settled + 6 else settled, peak - 6)
    attack = next(i for i, v in enumerate(judged) if v >= settled - 1.5)
    delay = on - round(pressed / STEP)
    if delay > 10 and held_curve[min(5, len(held_curve) - 1)] < peak - 20:
        attack, delay = attack + delay, 0                                   # it comes out of the hiss that slowly
    early, late = loud(start + .1, start + .6), loud(max(start, end - .5), end)
    shape = late - early
    if late < noise + 6:                # gone into the hiss: go by how fast it got there
        goal = max(peak - 30, noise + 6)
        gone = max(i for i, v in enumerate(held_curve) if v > goal) + 1
        shape = min(shape, (goal - peak) / max(1, gone - min(top, 50)) / STEP * max(.5, held - .6))
    fall = 2 * shape / max(.5, pressed + held - start - .6)
    out |= {"peak_db": round(peak, 1), "clipped": audioop.max(sound, W) > 2 ** 31 * .985, "attack_ms": attack * 10, "delay_ms": delay * 10,
            "early_db": round(early, 1), "late_db": round(late, 1), "shape_db": round(shape, 1),
            "fall_db": round(fall, 1)}                                      # in two seconds
    if end - start > 1.85:
        loudest = max(sum(10 ** (v / 10) for v in judged[i:i + 10]) for i in range(len(judged) - 9)) / 10
        out["after_db"] = round(loud(start + 1.8, min(end, start + 2.2)) - 10 * math.log10(loudest), 1)     # how far down it is after two seconds
    loud_at = [i for i, v in enumerate(alive) if v > peak - 20]
    gap = max((b - a for a, b in zip(loud_at, loud_at[1:])), default=1)     # between two beats it is not over
    if last < len(held_curve) - 3 and (fall < -3 or len(held_curve) - last > 1.2 * gap):
        drop = last - max(i for i, v in enumerate(alive) if v > peak - 6)
        if _middle(held_curve[max(0, last - 25):last - 14] or [peak]) > peak - 12:                 # still there a moment ago: it broke off
            drop = min(drop, 20)
        out |= {"life_ms": (last + 1) * 10, "drop_ms": drop * 10}
    if off < len(curve) and (after := loud(max(start, off * STEP - .5), off * STEP)) > noise + 20:
        goal = max(after - 40, noise + 8)
        gone = next((i for i in range(off, len(curve)) if curve[i] <= goal), None)
        out["ring_ms"] = (len(curve) if gone is None else gone) * 10 - off * 10
        out["still_ringing"] = gone is None

    # how it moves from the held part, tone and width too. Those of a sound that dies down are from its loud part, the end is not what one hears
    a, z = start + min(1.0, max(.02, end - start - 1)), end - .1
    if z - a < .3 or loud(a, a + .5) < max(noise + 20, peak - 45):
        a, z = start + .01, min(end, start + .3)
    fades = fall <= -6 or "life_ms" in out
    b, y = (start + .01, max(start + .05, min(end, start + (last + 1) * STEP))) if fades else (a, z)
    quiet = sides(.02, max(.03, pressed - .03))
    hiss, louder = _powers(quiet), max((0, 1), key=lambda s: level(sides(b, y)[s]))
    if loud(b, y) > noise + 15:
        bright, sure = _bright([sides(b, y if fades else min(b + .5, y))[louder]], _powers([quiet[louder]]))
        if sure or bright < -30:
            out["bright_db"] = round(bright, 1)
        out["balance_db"] = round(level(part(left, b, y)) - level(part(right, b, y)), 1)
        out["width_db"] = round(_middle([_width(part(left, t, t + .02), part(right, t, t + .02))
                                         for t in (b + .02 * n for n in range(max(1, int((y - b) / .02))))]), 1)
    sides_db: list[float] = []
    high_db: list[float] = []
    if z - a > .5:
        times = [a + .25 * n for n in range(int((z - a) / .25))]
        parts = [(level(part(left, t, t + .25)), level(part(right, t, t + .25))) for t in times]
        both = [loud(t, t + .25) for t in times]
        out |= {"moves_db": round(max(both) - min(both), 1), "pan_moves_db": round(max(x - y for x, y in parts) - min(x - y for x, y in parts), 1)}
        for name, long in ("tone_steps_db", .1), ("tone_range_db", .25):                    # both sides together, or going round is taken for it
            tones = [_bright(sides(t, t + long), hiss) for t in (a + long * n for n in range(int((z - a) / long))) if loud(t, t + long) > noise + 20]
            tones = [db for db, sure in tones if sure]
            if len(tones) > 3:
                out[name] = round(max(tones) - min(tones) if long > .1 else sum(abs(x - y) for x, y in zip(tones, tones[1:])) / (len(tones) - 1), 1)
        a_step, z_step = round(start / STEP) + 30, min(off, len(curve)) - 10
        clear = next((i for i in range(a_step, z_step) if curve[i] < noise + 12), z_step)
        out["pulse_hz"], out["pulse_db"] = _pulse(curve[a_step:clear])
        if abs(out.get("balance_db", 99)) < 25:                             # the high part too: that is where one hears a speaker turn
            high = [[_powers([side[i * size:(i + 1) * size]])[1] for i in range(a_step, clear)] for side in (left, right)]
            sides_db = [x - y for x, y in zip(levels[0][a_step:clear], levels[1][a_step:clear])]
            high_db = [10 * math.log10(max(x, 1e-19) / max(y, 1e-19)) for x, y in zip(*high)]
            out["pan_hz"], out["pan_db"] = _pulse(sides_db, .6, 1)
            out["high_pan_hz"], out["high_pan_db"] = _pulse(high_db, .6, 1)

    # the same stretch of every note, to compare it with another one
    same = min(end, pressed + SAME)
    out["same_db"] = [round(loud(x, y), 1) for x, y in ((pressed, pressed + 1), (pressed + 1, same), (same - .5, same))]
    bright, sure = _bright(sides(pressed, same), hiss)
    if sure:
        out["same_bright_db"] = round(bright, 1)
    a = max(pressed, start) + .35
    z = min(same, start + STEP * max(i for i, v in enumerate(held_curve) if v > min(peak - 1, max(noise + 20, peak - 40))))
    if z - a < .8 or not (pitched or wheel):
        return out
    hiss_power, two = 10 ** (noise / 10), sorted(sides(a, z), key=level, reverse=True)                  # one side at a time: added up, they may cancel
    there, power, step, n = _heard(two[0])
    if pitched:
        out["parts_db"] = _octaves(power, step, note)
    if (wide := _wide(power, step, n, hiss_power)) is not None:
        out["wide_cents"] = wide
    if wheel:
        whole = sum(power[round(THIRDS[0] / step):round(THIRDS[-1] / step)]) or 1
        out["where"] = [round(100 * sum(power[round(x / step):round(y / step)]) / whole, 1) for x, y in zip(THIRDS, THIRDS[1:])]
        ways = [_wavers(there, power, step, n, hiss_power)]
        if level(two[1]) > noise + 20:
            there, power, step, n = _heard(two[1])
            ways.append(_wavers(there, power, step, n, hiss_power))
        out["wavers"] = {"pitch": [max(both) for both in zip(*filter(None, ways))]}
        x, y = round(start / STEP) + 30, round(z / STEP)
        for name, way in (("loud", curve[x:y]), ("sides", sides_db[:y - x]), ("high_sides", high_db[:y - x])):
            if len(way) > 50:
                out["wavers"][name] = _sways(way, STEP)
    return out


def _width(left: bytes, right: bytes) -> float:
    """How different the sides are, whichever is louder. Only one of them there: not at all."""
    a, b = audioop.rms(left, W), audioop.rms(right, W)
    if min(a, b) * 18 <= max(a, b):
        return -60.0
    left, right = audioop.mul(left, W, .5 * min(1, b / a)), audioop.mul(right, W, .5 * min(1, a / b))
    return max(-60.0, min(60.0, level(audioop.add(left, audioop.mul(right, W, -1), W)) - level(audioop.add(left, right, W))))


def _with_all(m: dict, others: Sequence[dict]) -> bool:
    """A pulse that is as fast on other keys is made by the sound. Two voices a little apart beat too, but on every key at another speed."""
    speeds = [o["pulse_hz"] for o in others if o.get("pulse_db", 0) >= 3]
    return not others or sum(abs(hz / m["pulse_hz"] - 1) < .12 for hz in speeds) >= min(2, len(others))


def _wanders(m: dict) -> float:
    """How much its loudness goes up and down, besides fading or growing."""
    return m.get("moves_db", 0) - abs(m.get("shape_db", 0))


def _alike(speeds: Sequence[float]) -> list[float]:
    """The most of these speeds that are nearly the same."""
    return max(([x for x in speeds if abs(x - hz) < max(.11, .08 * hz)] for hz in speeds), key=len, default=[])


def _swing(notes: Sequence[dict]) -> tuple[bool, float]:
    """Does it go from side to side, and how often a second? If three keys do it at nearly the same speed it is the sound, and it is
    said of all of them. An organ's speaker may only be heard in the high part. If most keys do it strongly, each at its own speed,
    it is said too, with 0 for the speed."""
    if len(notes) == 1:
        there = notes[0].get("pan_db", 0) >= 5
        return there, notes[0]["pan_hz"] if there else 0
    for what, least in (("pan", 3), ("high_pan", 5.5)):
        alike = _alike([m[f"{what}_hz"] for m in notes if m.get(f"{what}_db", 0) >= least])
        if len(alike) >= 3:
            return True, _middle(alike)
    return sum(m.get("pan_db", 0) >= 8 for m in notes) >= max(3, len(notes) * .6), 0


def together(notes: Sequence[dict]) -> dict:
    """What is decided once for a sound, over all the keys it was heard on. From one key to the next these come and go by chance."""
    found = [m["parts_db"] for m in notes if "parts_db" in m]
    octave = 0
    if found and len(found) >= len(notes) / 2:
        db = {k: _middle(column) for k, column in zip(PARTS, zip(*found))}
        if db[.25] >= -3 or min(db[.25], db[.75]) >= -12:
            octave = -2
        elif db[.5] >= -17:
            octave = -1
        elif max(v for k, v in db.items() if k not in (2, 4, 6)) < -30:
            octave = 2 if max(db[2], db[6]) < -30 else 1
    swings, hz = _swing(notes)
    return {"octave": octave, "attack_ms": _middle([m["attack_ms"] for m in notes]), "swings": swings, "swing_hz": hz}


def words(m: dict, others: Sequence[dict] = (), sound: dict | None = None) -> dict[str, str]:
    """In his words. group is the one word to sort by. others: the same sound on other keys, if it is an instrument.
    sound: what together() says of it."""
    if m.get("silent"):
        return {"group": "Silent", "start": "", "holds": "no sound on this key", "ring": "", "tone": "", "stereo": "", "extra": ""}
    sound = sound or together([m, *others])
    a, s, ring, life = m["attack_ms"], m["fall_db"], m.get("ring_ms"), m.get("life_ms")
    short = life is not None and life <= 600 and s <= -12
    ends = life is not None and not short and m["drop_ms"] < min(400, .25 * life)
    swell = ends and a > 400 and life - a < .4 * life
    bright, width = m.get("bright_db"), m.get("width_db")
    quick = 100 if sound["attack_ms"] > 130 else 150                    # near the limit the other keys decide
    far = s <= -12 or s <= -6 and m.get("after_db", 0) <= -12           # one that falls fast and then stays has faded too
    out = {"start": "instant" if a <= 30 else "quick" if a <= quick else "soft" if a <= 500 else "slow swell",
           "holds": "short hit" if short else "swells, then stops" if swell else "ends by itself" if ends else
                    "holds" if s > -3 else "fades" if far else "fades a little",
           "ring": "" if ring is None else "stops" if ring < 300 else "short" if ring < 900 else "medium" if ring < 1500 else "long",
           "tone": "" if bright is None else "dark" if bright < -30 else "warm" if bright < -24 else "medium" if bright < -18 else "bright",
           "stereo": "" if width is None else "mono" if width < -20 else "some" if width < -8 else "wide"}
    extra, stays = [], life is None and s > -12
    pulses = m.get("pulse_db", 0) >= 5
    beats = pulses and not _with_all(m, others)
    pulses &= not beats
    slow = stays and not beats and _wanders(m) > 5 and (            # on one key only it is voices that beat by chance
        not others or sum(_wanders(o) > 2.5 for o in others) >= min(2, len(others)))
    tone = life is None and s > -6 and (m.get("tone_steps_db", 0) >= 2.2 or m.get("tone_range_db", 0) >= 8)
    if m["delay_ms"] >= 250:
        extra.append(f"starts {m['delay_ms'] / 1000:.1f} seconds after the key")
    if n := sound["octave"]:
        extra.append(f"sounds {abs(n)} octave{'s' if abs(n) > 1 else ''} {'up' if n > 0 else 'down'}")
    if pulses:
        extra.append(f"pulses {m['pulse_hz']:.0f} times a second" if m["pulse_hz"] >= 1.5 else "pulses slowly")
    elif slow:
        extra.append("its loudness moves")
    if tone:
        extra.append("its tone moves")
    if sound["swings"]:
        extra.append("moves side to side")
    elif abs(m.get("balance_db", 0)) > 6:
        extra.append(f"on the {'left' if m['balance_db'] > 0 else 'right'}")
    if sound.get("apart"):
        extra.append(f"two layers tuned about {sound['apart']} cents apart")
    out["extra"] = ", ".join(extra)
    out["group"] = ("Short hit" if short else "Swells and stops" if swell else "Fades away" if ends else
                    "Moves by itself" if stays and pulses or slow or tone else "Fades away" if s <= -6 or life is not None else
                    "Slow pad" if sound["attack_ms"] > 130 else "Steady")
    return out
