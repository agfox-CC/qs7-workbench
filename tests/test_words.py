import pytest

from qs7 import words
from qs7.codec import LAYOUT

EVERY = [(layer, key) for layer in (None, 3) for key in words.keys(layer)]


def test_every_setting_is_there():
    assert len(words.keys(None)) == len(LAYOUT["mix_channel"]) and len(words.keys(2)) == len(LAYOUT["sound"])
    assert words.field(None, "Level/Volume")["bit"] == 12
    assert words.field(0, "Level/Volume")["bit"] == 14


@pytest.mark.parametrize("layer, key", EVERY)
def test_parse_reads_back_text(layer, key):
    for raw in range(words.field(layer, key)["max"] + 1):
        shown = words.text(layer, key, raw)
        assert words.parse(layer, key, shown) == raw, shown
        assert words.parse(layer, key, f"  {shown.upper()} ") == raw, shown


@pytest.mark.parametrize("layer, key", EVERY)
def test_every_value_that_fits_can_be_shown(layer, key):
    shown = [words.text(layer, key, raw) for raw in range(1 << words.field(layer, key)["bits"])]
    assert all(shown) and len(set(shown)) == len(shown)


@pytest.mark.parametrize("layer, key", EVERY)
def test_nonsense_is_no_change(layer, key):
    for typed in ("", "  ", "-", "+", "999", "-999", "1e3", "\u0663", "nonsense", "<", ">", "\n", "1 2", "12.5", "9" * 5000):
        assert words.parse(layer, key, typed) is None, typed[:20]


@pytest.mark.parametrize("layer, key, wanted", [
    (None, "Level/Volume", "Volume"), (None, "Level/Pan", "Pan"), (None, "Level/Effect Level", "Effect send"),
    (None, "Pitch/Octave", "Octave"), (None, "Pitch/Semitone", "Half steps"),
    (None, "Range/Low Limit", "Lowest key"), (None, "Range/High Limit", "Highest key"),
    (0, "Level/Volume", "Volume"), (0, "Level/Pan", "Pan"), (0, "Level/Effect Level", "Effect send"),
    (0, "Pitch/Semitone", "Half steps"), (0, "Pitch/Detune", "Fine tune"),
    (0, "Filter/Frequency", "Filter cutoff"), (0, "Voice/Sample", "Waveform"),
    (0, "Filter/Filter Envelope Depth", "Filter envelope amount"),
    (0, "Filter Env/Attack", "Filter envelope attack"), (0, "Amp Env/Release", "Volume envelope release"),
])
def test_labels_are_the_words_on_the_screens(layer, key, wanted):
    assert words.label(layer, key) == wanted


@pytest.mark.parametrize("layer", [None, 0])
def test_no_two_settings_share_a_label(layer):
    labels = [words.label(layer, key) for key in words.keys(layer)]
    assert len(set(labels)) == len(labels)
    for text in labels:
        assert text[0].isupper() and "\N{EM DASH}" not in text


@pytest.mark.parametrize("layer, key, raw, shown", [
    (None, "Level/Volume", 0, "0"), (None, "Pitch/Octave", 3, "+1"), (None, "Pitch/Semitone", 0, "-12"),
    (None, "Pitch/Semitone", 12, "0"), (None, "Level/Pan", 2, "<1"), (None, "Level/Pan", 3, "center"),
    (None, "Range/Low Limit", 0, "C-2"), (None, "Range/Low Limit", 60, "C3"), (None, "Level/Enable", 1, "On"),
    (None, "Program/Bank", 4, "GenMIDI"), (None, "Program/Bank", 8, "Card bank 8"),
    (None, "Level/Pan", 7, "sound's own"), (None, "Level/Output", 3, "sound's own"),
    (None, "Level/Effect Level", 99, "99"), (None, "Level/Effect Level", 100, "sound's own"),
    (None, "Level/Effect Bus", 0, "1"), (None, "Level/Effect Bus", 4, "sound's own"),
    (1, "Pitch/Semitone", 12, "-12"), (1, "Pitch/Detune", 95, "-4"), (1, "Filter/Filter Envelope Depth", 131, "+32"),
    (1, "Level/Effect Bus", 1, "2"), (1, "Voice/Sample Group", 8, "Synth"), (1, "Voice/Sample Group", 24, "Group 24"),
    (1, "Voice/Sample", 0, "Off"), (1, "Voice/Sample", 41, "Sample 41"), (1, "Mod 1/Destination", 3, "Effect send"),
    (1, "Mod 1/Destination", 31, "Glide time"), (1, "Mod 1/Source", 23, "Tracking curve"),
    (1, "Pitch/Keyboard Mode", 3, "1-PMono"),
])
def test_values_in_words(layer, key, raw, shown):
    assert words.text(layer, key, raw) == shown


@pytest.mark.parametrize("layer, key, raw, shown", [
    (0, "Filter/Frequency", 112, "112"), (0, "Pitch/Pitch Envelope Depth", 227, "+128"),
    (0, "Track Gen/Input", 30, "30"), (0, "Track Gen/Input", 24, "Tracking steps"), (0, "Level/Pan", 7, "7"),
])
def test_numbers_above_the_top_show_as_they_are_but_cannot_be_typed(layer, key, raw, shown):
    assert words.text(layer, key, raw) == shown
    assert words.parse(layer, key, shown) is None


@pytest.mark.parametrize("layer, key, typed, raw", [
    (None, "Pitch/Octave", "1", 3), (None, "Pitch/Octave", "+1", 3), (None, "Pitch/Octave", "-0", 2),
    (None, "Pitch/Semitone", "\N{MINUS SIGN}12", 0), (None, "Level/Volume", " 007 ", 7), (None, "Level/Volume", "100", None),
    (None, "Range/Low Limit", "c#3", 61), (None, "Range/Low Limit", "Db3", 61), (None, "Range/Low Limit", "bb2", 58),
    (None, "Range/Low Limit", "b2", 59), (None, "Range/Low Limit", "C -2", 0), (None, "Range/Low Limit", "cb-2", None),
    (None, "Range/Low Limit", "g#8", None), (None, "Range/Low Limit", "C\N{MUSIC SHARP SIGN}3", 61),
    (None, "Level/Pan", "center", 3), (None, "Level/Pan", "cen", 3), (None, "Level/Pan", "<2", 1), (None, "Level/Pan", "2>", 5),
    (None, "Level/Pan", "< 2", 1), (None, "Level/Pan", "own", 7), (None, "Level/Effect Level", "100", None),
    (None, "Level/Effect Level", "sound\N{RIGHT SINGLE QUOTATION MARK}s own", 100),
    (None, "Level/Enable", "on", 1), (None, "Level/Enable", "o", None),
    (0, "Mod 1/Destination", "pitch", 0), (0, "Mod 1/Destination", "cutoff", 1), (0, "Voice/Sample Group", "syn", 8),
])
def test_what_he_may_type(layer, key, typed, raw):
    assert words.parse(layer, key, typed) == raw


def test_low_and_high_are_shown_numbers():
    assert (words.low(None, "Pitch/Semitone"), words.high(None, "Pitch/Semitone")) == (-12, 12)
    assert (words.low(0, "Pitch/Detune"), words.high(0, "Pitch/Detune")) == (-99, 99)
    assert (words.low(0, "Filter/Frequency"), words.high(0, "Filter/Frequency")) == (0, 99)


def test_note_names():
    assert [words.note(n) for n in (0, 28, 59, 60, 61, 103, 127)] == ["C-2", "E0", "B2", "C3", "C#3", "G6", "G8"]
