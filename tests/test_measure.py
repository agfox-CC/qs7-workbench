"""Measuring recordings, on made-up sounds whose right answer is known."""
import array
import math
import random

import pytest

from qs7.measure import PARTS, RATE, SPEEDS, THIRDS, measure, together, words

PRESS = .3
_rnd = random.Random(1)
HISS = [_rnd.gauss(0, 1) for _ in range(RATE + 7)]          # once, since it is slow to make


def made(seconds=6.3, note=60, level=-20.0, press=PRESS, release=4.3, attack=0.0, fade=0.0, ring=.1, side=0.0, harmonics=(1.0,), detune=0.0,
         wobble=0.0, hiss=-90.0, octave=0, rate=2.0, pan=0.0, ends=0.0, right=1.0, vibrato=0.0):
    """A tone. level in dB peak, fade in dB a second while held, ring in seconds for 40 dB, side 0 same on both sides to 1 opposite,
    detune in cents apart, wobble in dB and pan in dB rate times a second, ends: gone so many seconds after the key, right: that side's share,
    vibrato in cents up and down, five times a second."""
    f, amp = 440 * 2 ** ((note - 69) / 12 + octave), 2 ** 31 * 10 ** (level / 20) / sum(harmonics)
    out, noise = array.array("i"), 2 ** 31 * 10 ** (hiss / 20)
    for i in range(int(seconds * RATE)):
        t, left, other_side = i / RATE - press, noise * HISS[i % len(HISS)], noise * HISS[(i * 5 + 3) % len(HISS)]
        if t >= 0:
            held = min(t, release - press)
            swing = math.sin(2 * math.pi * rate * t)
            env = (min(1, t / attack) if attack else 1) * 10 ** ((-fade * held - (40 * (t - held) / ring) - wobble * (.5 + .5 * swing)) / 20)
            if ends and t > ends:
                env = 0
            if env > 1e-6:
                w = 2 * math.pi * f * (t - vibrato * math.log(2) / 1200 * math.cos(10 * math.pi * t) / (10 * math.pi))
                a = sum(h * math.sin(w * (n + 1)) for n, h in enumerate(harmonics))
                b = sum(h * math.sin(w * 2 ** (detune / 1200) * (n + 1)) for n, h in enumerate(harmonics)) if detune else a
                tone, other = amp * env * (a + b) / 2, amp * env * math.cos(w)
                lean = 10 ** (pan * swing / 40)
                left, other_side = left + (tone * (1 - side) + other * side) * lean, other_side + (tone * (1 - side) - other * side) / lean * right
        out.append(int(left))
        out.append(int(other_side))
    return out.tobytes()


def look(note=60, release=4.3, wheel=False, **how):
    return measure(made(note=note, release=release, **how), note, PRESS, release, wheel=wheel)


def pasted(*parts):
    """Sounds one after another: what each is made like, and until when it goes."""
    out = array.array("i")
    for how, until in parts:
        out.extend(array.array("i", made(**how))[len(out):int(until * RATE) * 2])
    return out.tobytes()


def test_a_steady_tone():
    m = look()
    assert m["peak_db"] == pytest.approx(-23, abs=.5) and m["noise_db"] == pytest.approx(-90, abs=2)     # rms of a sine
    assert m["attack_ms"] <= 20 and abs(m["shape_db"]) < 1 and m["ring_ms"] == pytest.approx(100, abs=30)
    assert m["width_db"] < -40 and abs(m["balance_db"]) < .5 and m["moves_db"] < 1
    assert m["bright_db"] == pytest.approx(20 * math.log10(2 * math.pi * 261.6 / RATE), abs=.3)
    w = words(m)
    assert (w["start"], w["holds"], w["ring"], w["stereo"], w["group"]) == ("instant", "holds", "stops", "mono", "Steady")
    assert w["extra"] == "" and together([m])["octave"] == 0


def test_silence_is_said_and_nothing_else_is_made_up():
    m = look(level=-200)
    assert m["silent"] and "peak_db" not in m
    assert words(m)["group"] == "Silent"


@pytest.mark.parametrize("how, key, want", [
    ({"attack": .4}, "start", "soft"), ({"attack": 1.5}, "start", "slow swell"), ({"attack": .1}, "start", "quick"),
    ({"fade": 2.5}, "holds", "fades a little"), ({"fade": 11}, "holds", "fades"), ({"fade": 60}, "holds", "short hit"),
    ({"ring": .7}, "ring", "short"), ({"ring": 1.2}, "ring", "medium"), ({"ring": 1.9}, "ring", "long"),
    ({"side": .5}, "stereo", "wide"), ({"harmonics": (1,) * 30}, "tone", "bright"), ({"fade": 6}, "group", "Fades away"), ({"fade": 1}, "group", "Steady"),
    ({"fade": 60}, "group", "Short hit"), ({"attack": .6}, "group", "Slow pad"), ({"wobble": 12}, "group", "Moves by itself")])
def test_words(how, key, want):
    assert words(look(**how))[key] == want


def test_a_short_sound_gets_its_tone_and_width_from_while_it_sounded():
    m = look(fade=90, side=.5, harmonics=(1,) * 30)
    w = words(m)
    assert (w["holds"], w["tone"], w["stereo"]) == ("short hit", "bright", "some")      # only the lowest of the 30 is on opposite sides


def test_an_octave_down_is_said():
    assert "1 octave down" in words(look(octave=-1))["extra"]


def test_a_recording_that_ends_early_because_the_sound_died():
    m = measure(made(seconds=1.8, fade=90), 60, PRESS, 4.3)
    assert m["shape_db"] < -30 and words(m)["group"] == "Short hit"


def test_how_long_the_key_was_held_does_not_change_the_word():
    """The vibraphone fell 38 dB in the four seconds it was held and was called a short hit, like a drum."""
    for release in (2.8, 4.3, 5.8):
        m = measure(made(seconds=release + 1, release=release, fade=10), 60, PRESS, release)
        assert m["fall_db"] == pytest.approx(-20, abs=1.5) and words(m)["holds"] == "fades"


def test_a_click_at_the_start_of_a_sound_that_goes_on_is_no_short_hit():
    """A quiet synth bass: 20 dB down after a quarter second, and then it stays."""
    click, stays = made(fade=90), made(level=-42)
    both = array.array("i", (a + b for a, b in zip(array.array("i", click), array.array("i", stays))))
    m = measure(both.tobytes(), 60, PRESS, 4.3)
    assert words(m)["holds"] != "short hit"


def test_a_tone_that_jumps_by_itself_while_its_loudness_stays():
    """Hold & Sample: a new filter setting twice a second."""
    out = array.array("i")
    parts = [array.array("i", made(note=60, harmonics=h)) for h in ((1.0,), (1.0, 0, 0, 0, 0, 0, 0, .5))]
    for i in range(0, len(parts[0]), RATE):
        out.extend(parts[i // RATE % 2][i:i + RATE])
    m = measure(out.tobytes(), 60, PRESS, 4.3)
    assert "tone moves" in words(m)["extra"] and words(m)["group"] == "Moves by itself"
    assert "tone moves" not in words(look(harmonics=(1, .5, .3)))["extra"]


def test_sounds_before_the_note_show_as_noise():
    assert look(hiss=-50)["noise_db"] > -60


def test_a_quiet_short_sound_is_not_called_long_because_it_sinks_into_the_hiss():
    assert words(look(level=-50, fade=60))["holds"] == "short hit"
    assert words(look(level=-50, fade=8))["holds"] == "fades"


def test_sides_that_cancel_each_other_do_not_hide_the_sound():
    """A stereo piano: added together, its left and right take away each other's lowest part."""
    m, plain = look(side=1, fade=4), look(fade=4)
    assert m["peak_db"] == pytest.approx(plain["peak_db"], abs=.5) and m["shape_db"] == pytest.approx(plain["shape_db"], abs=1)
    assert together([m])["octave"] == 0 and words(m)["stereo"] == "wide" and m["bright_db"] == pytest.approx(plain["bright_db"], abs=.5)


# found by the check of the first 20 sounds

@pytest.mark.parametrize("hz", [2, 5, 8])
def test_a_tremolo_is_heard_at_any_usual_speed_also_while_the_sound_fades(hz):
    """Averaged over a quarter second, one whole pulse disappeared."""
    m = look(wobble=10, rate=hz)
    assert m["pulse_hz"] == pytest.approx(hz, abs=.3) and words(m)["group"] == "Moves by itself" and "pulses" in words(m)["extra"]
    m = look(wobble=10, rate=hz, fade=5)
    assert m["pulse_hz"] == pytest.approx(hz, abs=.3) and "pulses" in words(m)["extra"]


@pytest.mark.parametrize("hz", [1, 5])
def test_a_sound_that_goes_from_side_to_side(hz):
    w = words(look(pan=12, rate=hz))
    assert "side to side" in w["extra"] and w["stereo"] == "mono"


def test_a_plain_fade_or_a_low_note_does_not_pulse():
    for how in ({"fade": 5}, {"note": 28}, {"attack": 1.5}, {"note": 36, "harmonics": (1, .7, .5, .3)}):
        m = look(**{"note": 60, **how})
        assert "pulses" not in words(m)["extra"], how


def test_a_swell_that_stops_is_no_short_hit():
    """A reversed cymbal: "Over in about half a second" was said of one that swells for two."""
    for length in (1.0, 2.0):
        w = words(look(fade=-40 / length, level=-60, ends=length))
        assert (w["group"], w["holds"]) == ("Swells and stops", "swells, then stops"), length


def test_a_sound_that_ends_by_itself_after_a_while_is_no_short_hit():
    for ends in (1.5, 2.0):
        for fade in (0, -1):
            w = words(look(ends=ends, fade=fade))
            assert w["group"] == "Fades away" and w["holds"] == "ends by itself", (ends, fade)
    assert words(look(ends=.4))["group"] == "Short hit"


def test_a_sound_that_breaks_off_ends_by_itself_also_if_it_had_got_quieter():
    """A flute from tapes stops after five and a half seconds, and the page said "stays up" in the group "Fades away"."""
    w = words(look(fade=1.7, ends=5.4, release=6.3, seconds=7))
    assert (w["group"], w["holds"]) == ("Fades away", "ends by itself")
    assert words(look(fade=9, release=6.3, seconds=7))["holds"] == "fades", "one that sinks away does not break off"


def added(*sounds):
    """These sounds at the same time."""
    return array.array("i", map(sum, zip(*(array.array("i", s) for s in sounds)))).tobytes()


def test_a_sound_that_is_far_down_after_two_seconds_fades():
    """A guitar pad 19 dB down after two seconds was said to fade a little: it had lost most of it at the start."""
    m = measure(added(made(fade=30), made(level=-35, fade=1.5)), 60, PRESS, 4.3)
    assert m["after_db"] < -14 and words({**m, "fall_db": -8})["holds"] == "fades"
    assert words({**m, "fall_db": -8, "after_db": -11})["holds"] == "fades a little"
    assert words({**m, "fall_db": -4})["holds"] == "fades a little", "it is steady all the same, after its loud start"


def swept(seconds, low=1.0, high=30.0, there=False):
    """A tone whose high part comes and goes in so many seconds, or only comes."""
    plain, rich = (array.array("i", made(harmonics=h)) for h in ((1.0,), (1.0, *(0,) * 14, .5)))
    out = array.array("i")
    for i in range(0, len(plain)):
        t = i // 2 / RATE - PRESS
        share = min(1, max(0, t / seconds)) if there else .5 - .5 * math.cos(2 * math.pi * t / seconds)
        out.append(int(plain[i] * (1 - share) + rich[i] * share))
    return measure(out.tobytes(), 60, PRESS, 4.3)


def test_a_slow_filter_sweep_moves_by_itself():
    """Only jumps were seen, no slow way up and down."""
    for m in (swept(4), swept(8), swept(4, there=True)):
        assert words(m)["group"] == "Moves by itself" and "tone moves" in words(m)["extra"]


def test_the_octave_is_the_one_he_hears_not_the_loudest_part():
    clav = look(octave=-1, harmonics=(.63, 1.0, .5))                    # half the key's pitch, and its second part is the loudest
    assert "1 octave down" in words(clav)["extra"]
    choir = look(harmonics=(.5, 1.0, .45, .3))                          # the second part is loud, but the note is the key's own
    assert "octave" not in words(choir)["extra"]
    assert "1 octave up" in words(look(octave=1, harmonics=(1, .4)))["extra"]
    assert "2 octaves down" in words(look(note=72, octave=-2, harmonics=(.6, .8, .7, 1, .6)))["extra"]


def test_a_sound_that_is_there_at_once_and_grows_a_little_is_not_slow():
    for fade in (-2, -3):
        w = words(look(fade=fade, level=-30, release=2.3))
        assert w["start"] == "instant" and w["group"] == "Steady"
    assert words(look(detune=24, harmonics=(1, .5, .3, .2)))["start"] == "instant"


def test_a_sound_that_comes_late_says_so():
    m = measure(made(press=1.2), 60, PRESS, 4.3)
    assert m["delay_ms"] == pytest.approx(900, abs=20) and "0.9 seconds after the key" in words(m)["extra"]


def test_the_hiss_does_not_make_a_quiet_dark_sound_bright():
    assert words(look(note=36, level=-62))["tone"] in ("dark", "")
    assert words(look(level=-48, harmonics=(1,) * 30))["tone"] == "bright"
    assert words(look(note=36))["tone"] == "dark"


def test_a_sound_on_one_side_is_not_wide():
    for right in (0, .3):
        w = words(look(right=right))
        assert w["stereo"] == "mono" and "on the left" in w["extra"]


def test_two_voices_that_beat_are_no_tremolo():
    """A saw lead beat twice a second on one key and seven times on another. A tremolo is as fast on every key."""
    def at(hz):
        return look(wobble=10, rate=hz)
    lead, tremolo = words(at(2), [at(5), at(7), at(3)]), words(at(5), [at(5), at(5.2), at(3)])
    assert lead["group"] == "Steady" and lead["extra"] == ""
    assert tremolo["group"] == "Moves by itself" and "pulses 5 times a second" in tremolo["extra"]


# found by the check of the first 150 sounds

def test_the_words_come_from_the_first_four_seconds_however_long_the_key_is_held():
    """An organ got one group from a four second note and another from a six second one."""
    for later in ({"harmonics": (1.0, *(0,) * 14, .5)}, {"level": -36}, {"level": -8}):
        sound = pasted(({"fade": 2.6, "release": 4.3}, 4.3), ({"seconds": 7.5, "release": 6.3, **later}, 7.5))
        short, long = (measure(sound, 60, PRESS, release) for release in (4.3, 6.3))
        assert long["fall_db"] == pytest.approx(short["fall_db"], abs=.1)
        assert words(long)["group"] == words(short)["group"] == "Steady" and words(long)["extra"] == ""


def test_the_same_stretch_of_a_long_and_a_short_note():
    """The wheel was said to make every piano louder, because its note was the shorter one."""
    long, short = look(fade=8, release=6.3, seconds=7), look(fade=8, release=2.8, seconds=3.5)
    assert long["same_db"] == pytest.approx(short["same_db"], abs=.2) and long["same_bright_db"] == pytest.approx(short["same_bright_db"], abs=.2)


@pytest.mark.parametrize("note", [28, 40, 60, 84])
def test_how_wide_the_pitch_wavers(note):
    """Measured round the lowest part, no bass ever had a vibrato, and one that faded fast seemed to have some."""
    rich = {"note": note, "harmonics": [1 / n for n in range(1, 16)]}
    assert look(**rich)["wide_cents"] < 2 and look(fade=20, **rich)["wide_cents"] < 3
    assert look(vibrato=30, **rich)["wide_cents"] > 12 > 1.8 * look(wobble=6, rate=5, **rich)["wide_cents"]


def test_a_key_held_for_two_seconds_is_long_enough_for_the_octave_and_the_pitch():
    m = look(release=PRESS + 2, seconds=2.6, octave=-1, harmonics=(1, .5, .3), note=72)
    assert "1 octave down" in words(m)["extra"] and "wide_cents" in m


def most(wavers):
    """At which speed it wavers most, and how much."""
    return max(zip(wavers, SPEEDS))[::-1]


def test_how_much_a_note_wavers_at_every_speed():
    """What the wheel does is found by comparing these. The pitch in cents, the rest in dB, from the lowest to the highest."""
    rich = {"harmonics": [1 / n for n in range(1, 16)]}
    still = look(wheel=True, **rich)["wavers"]
    assert all(max(still[what]) < 1 for what in ("loud", "sides", "high_sides")) and max(still["pitch"]) < 3
    assert most(look(wheel=True, vibrato=20, **rich)["wavers"]["pitch"]) == (5, pytest.approx(40, abs=6))
    tremolo = look(wheel=True, wobble=6, rate=6, **rich)["wavers"]
    assert most(tremolo["loud"]) == (6, pytest.approx(6, abs=1)) and max(tremolo["pitch"]) < 6, "a tremolo is no vibrato"
    swing = look(wheel=True, pan=5, rate=7, **rich)["wavers"]
    assert most(swing["sides"]) == (7, pytest.approx(10, abs=1.5)) and most(swing["high_sides"]) == (7, pytest.approx(10, abs=1.5))
    assert "wavers" not in look(), "it takes time, and only the wheel asks for it"


def test_two_voices_that_beat_have_no_vibrato():
    """In each part of the sound they beat at another speed. A vibrato has one."""
    beating = look(wheel=True, detune=12, harmonics=[1 / n for n in range(1, 16)])["wavers"]["pitch"]
    assert max(beating) < 14


@pytest.mark.parametrize("note", [40, 60, 84])
def test_a_vibrato_is_measured_on_low_and_high_keys_and_while_the_sound_fades(note):
    m = look(note=note, wheel=True, vibrato=15, fade=6, harmonics=[1 / n for n in range(1, 16)])
    assert most(m["wavers"]["pitch"]) == (5, pytest.approx(30, abs=8))


def test_where_the_sound_is():
    """In steps of a third of an octave: to see whether the wheel has changed the pitch."""
    where = look(wheel=True, harmonics=(1.0, 0, 0, 1.0))["where"]
    assert sorted(where)[-2:] == [pytest.approx(50, abs=2)] * 2 and sum(where) == pytest.approx(100, abs=1)
    assert [low <= f < high for f, i in zip((261.6, 1046.5), [i for i, v in enumerate(where) if v > 10]) for low, high in [THIRDS[i:i + 2]]] == [True, True]


def heard(attack=10, **parts):
    """The numbers of a note that together() asks for. parts: dB under the strongest for a quarter, half and so on of the key's pitch."""
    names = {"quarter": .25, "half": .5, "three": .75, "own": 1, "twice": 2, "four": 4}
    db = {names[k]: v for k, v in parts.items()}
    return {"attack_ms": attack, "parts_db": [db.get(k, -60) for k in PARTS]}


def test_the_octave_is_decided_once_for_a_sound():
    """One key of a bass said an octave down, the next nothing, and one with nothing at the key's own pitch said an octave up."""
    down, not_down = heard(own=0, half=-6), heard(own=0, half=-30)
    assert together([down, down, not_down, down])["octave"] == -1 and together([not_down, down, not_down])["octave"] == 0
    assert together([heard(quarter=0, half=-9, three=-8, own=-47)] * 3)["octave"] == -2
    assert together([heard(half=0, own=-3, quarter=-39)] * 3)["octave"] == -1
    assert together([heard(twice=0, own=-60)] * 3)["octave"] == 1 and together([heard(four=0, own=-60)] * 3)["octave"] == 2
    assert together([{"attack_ms": 10}, {"attack_ms": 10}, down])["octave"] == 0, "one key of three is too few"
    assert "1 octave down" in words(look(), sound={**together([look()]), "octave": -1})["extra"], "said on every key, or on none"


def test_a_slow_start_is_decided_over_all_the_keys():
    """The same pad took 130 and 170 ms on the middle key in two recordings, on both sides of the limit."""
    pad, middle = [{"attack_ms": ms} for ms in (190, 150, 130)], look(attack=.13)
    assert words(middle, pad)["group"] == "Slow pad"
    assert words(middle, [{"attack_ms": ms} for ms in (60, 80, 100)])["group"] == "Steady"
    assert words(middle, pad)["start"] == "soft", "a slow pad with a quick start is two words against each other"
    assert words(look(attack=.05), pad)["start"] == "quick", "but one key of it may be quick"


def test_a_loudness_that_wanders_on_one_key_only_is_not_the_sound():
    """Voices of a pad or of an ensemble beat by chance on one key: a pad the trial called slow became "Moves by itself"."""
    def at(moves, **other):
        return {**look(), "moves_db": moves, "shape_db": 0, **other}
    calm, wanders, slow = at(1), at(3.5), at(5.7, attack_ms=190)
    assert words(slow, [at(o, attack_ms=190) for o in (1.1, 3.5, .8, 2.1)])["group"] == "Slow pad"
    assert "loudness moves" not in words(slow, [at(o, attack_ms=190) for o in (1.1, 3.5, .8, 2.1)])["extra"]
    assert words(at(9), [calm, wanders, wanders, calm])["group"] == "Moves by itself", "on two more keys it is the sound"
    assert words(at(9), [calm])["group"] == "Steady" and words(at(9), [wanders])["group"] == "Moves by itself"
    assert words(at(9))["group"] == "Moves by itself", "a rhythm is judged by itself: each key is another one"


def test_a_rhythm_let_go_between_two_beats_has_not_ended():
    """Of 26 moments to let go of the same key, 5 made it "Fades away"."""
    beats = array.array("i", made())
    for i in range(0, len(beats), 2):
        if (i / 2 / RATE - PRESS) % .5 > .2:
            beats[i] = beats[i + 1] = 0
    for release in (3.7, 3.9, 4.0, 4.1):
        m = measure(beats[:int(release * RATE) * 2].tobytes() + bytes(RATE * 8), 60, PRESS, release)
        assert "life_ms" not in m and words(m)["group"] == "Moves by itself", release


def test_tone_and_side_of_a_sound_that_fades_are_those_of_its_loud_part():
    """A biting guitar was called warm, after the hum that was left of it."""
    bite, hum = made(harmonics=[1] * 30, level=-6, fade=32, right=.8), made(level=-38, right=.1)
    m = measure(array.array("i", (a + b for a, b in zip(array.array("i", bite), array.array("i", hum)))).tobytes(), 60, PRESS, 4.3)
    assert words(m)["tone"] == "bright", words(m)["tone"]
    assert "on the" not in words(m)["extra"]


def test_a_slow_swing_from_side_to_side_is_found_and_said_once_for_the_sound():
    """The slow speaker of an organ turns 0.7 times a second. It was looked for from 0.8 on."""
    organ = [look(pan=4, rate=hz, release=6.3, seconds=7) for hz in (.7, .72, .68)]
    assert all(m["pan_hz"] == pytest.approx(.7, abs=.06) for m in organ)
    still = look()
    assert "side to side" in words(still, organ)["extra"] and together([still, *organ])["swing_hz"] == pytest.approx(.7, abs=.06)
    assert "side to side" not in words(still, organ[:2])["extra"], "two keys may be chance"
    each = [{**m, "pan_hz": hz, "high_pan_hz": hz, "pan_db": 5} for m, hz in zip(organ, (1.5, 2.4, 4))]
    assert "side to side" not in words(organ[0], each)["extra"], "each key at its own speed"


def test_a_strong_swing_is_said_also_if_every_key_has_its_own_speed():
    """An electric piano went 14 to 22 dB from side to side on four keys of six, and nothing was said."""
    still, swings = look(), [{**look(), "pan_hz": hz, "pan_db": 14} for hz in (1.3, 2.9, 5.4, 11.2)]
    assert "side to side" in words(still, [*swings, still])["extra"] and together([still, *swings, still])["swing_hz"] == 0, "no speed is the one of the sound"
    assert "side to side" not in words(still, [*swings[:3], still, still])["extra"], "half of the keys are too few"


def test_a_speaker_that_turns_only_the_high_part():
    """The low part of an organ stays where it is, and that is the loud one. The ear follows the high part."""
    long = {"release": 6.3, "seconds": 7}
    low = made(level=-14, **long)
    organ = [measure(added(low, made(note=108, level=-34, pan=12, rate=hz, **long)), 60, PRESS, 6.3) for hz in (.7, .72, .68)]
    assert all(m["pan_db"] < 3 and m["high_pan_db"] > 6 and m["high_pan_hz"] == pytest.approx(.7, abs=.11) for m in organ)
    assert "side to side" in words(look(), organ)["extra"]


def test_a_bright_part_that_goes_round_is_no_change_of_tone():
    """One side of a turning speaker gets brighter while the other gets darker."""
    plain, high = (array.array("i", made(harmonics=h)) for h in ((1.0,), (*(0,) * 14, 1.0)))
    out = array.array("i")
    for i, (a, b) in enumerate(zip(plain, high)):
        turn = 2 * math.pi * .7 * (i // 2) / RATE
        out.append(int(a / 2 + b / 8 * (math.sin(turn) if i % 2 else math.cos(turn))))
    w = words(measure(out.tobytes(), 60, PRESS, 4.3))
    assert w["group"] == "Steady" and "tone moves" not in w["extra"]


def test_layers_tuned_apart_are_said_with_their_number():
    m = look()
    assert words(m, sound={**together([m]), "apart": 24})["extra"] == "two layers tuned about 24 cents apart"
