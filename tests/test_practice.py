"""Practice mode without anything from a real QS7: sounds of our own under the factory names."""
import subprocess
import sys

import pytest

from conftest import ROOT
from qs7 import codec as c, practice
from qs7.catalog import drum_keys
from qs7.library import GENMIDI, KINDS, WAVES, read_user_bank, wave_name
from qs7.sim import SOUNDS, SimPort
from qs7.words import LAYER

NAMES = [name.rstrip() for bank in c.BANKS for name in c.FACTORY[bank]]
ON, TYPE, GROUP, SAMPLE, VOLUME = (LAYER[k] for k in (
    "Voice/Sound Enable", "Voice/Sound Type", "Voice/Sample Group", "Voice/Sample", "Level/Volume"))


def raw(program, layer, field):
    return c.get(program, c.SOUND_BITS[layer] + field["bit"], field["bits"])


def layers(program):
    """The layers that play, and are not drums."""
    return [i for i in range(4) if not raw(program, i, TYPE) and raw(program, i, ON)]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    return practice.library(tmp_path_factory.mktemp("practice"))


def test_640_sounds_under_the_factory_names(lib):
    assert [c.program_name(p) for p in practice.sounds()] == NAMES
    assert [(s.bank, s.number, s.name) for s in lib.sounds] == [(i // 128, i % 128, name) for i, name in enumerate(NAMES)]
    assert {s.kind for s in lib.sounds} == set(KINDS) and lib.user_from


def test_every_setting_is_one_the_qs7_can_have(lib):
    """Too high a number would be pulled down by a QS7, and the program would call that a difference."""
    for s in lib.sounds:
        for layer in range(4):
            if not raw(s.data, layer, TYPE):
                assert all(raw(s.data, layer, f) <= f["max"] for f in LAYER.values()), s.name


def test_one_to_three_layers_that_can_be_heard_with_waveforms_that_have_names(lib):
    counts = set()
    for s in lib.sounds:
        if drum_keys(s.data):
            continue
        playing = layers(s.data)
        counts.add(len(playing))
        for layer in playing:
            group, sample = raw(s.data, layer, GROUP), raw(s.data, layer, SAMPLE)
            assert raw(s.data, layer, VOLUME) > 20 and sample and wave_name(group, sample) in WAVES[group][1], s.name
    assert counts == {1, 2, 3}


def test_the_waveform_fits_the_kind_and_the_name(lib):
    def first(bank, number):
        p = lib.get(bank, number).data
        return WAVES[raw(p, 0, GROUP)][0], wave_name(raw(p, 0, GROUP), raw(p, 0, SAMPLE))
    fits = {"Piano": {"Piano", "Chromatic"}, "Organ": {"Organ", "Ethnic"}, "Bass": {"Bass", "Synth", "Wave"}, "Brass": {"Brass", "Synth"},
            "Guitar": {"Guitar", "Ethnic"}}
    for kind, groups in fits.items():
        assert {WAVES[raw(s.data, 0, GROUP)][0] for s in lib.find(kind=kind)} <= groups, kind
    for number, wave in ((57, "Trombone"), (68, "Oboe"), (71, "Clarinet"), (73, "Flute"), (104, "Sitar"), (105, "Banjo"), (11, "Vibraphone"),
                         (31, "ElecHarmnc"), (59, "HarmonMute"), (72, "Flute"), (114, "Steel Drum"), (47, "Timpani")):
        assert first(GENMIDI, number)[1] == wave


def test_sounds_that_should_differ_do(lib):
    assert len({s.data[10:] for s in lib.sounds}) > 600


def test_the_drum_kits_have_drums_where_a_drummer_looks_for_them(lib):
    kits = [s for s in lib.sounds if s.drums]
    assert len(kits) > 15 and {s.kind for s in kits} == {"Drums/Perc"} and "Disco Kit" in {s.name for s in kits}
    assert all({36, 38, 42, 46, 49} <= set(drum_keys(s.data)) for s in kits)


@pytest.mark.skipif(not SOUNDS.exists(), reason="the factory sounds are not in the library folder")
def test_none_of_it_is_a_copy_of_a_factory_sound(lib):
    real = SOUNDS.read_bytes()
    theirs = {real[i * 350 + 10 + 85 * n:][:85] for i in range(512) for n in range(4) if c.get(real[i * 350:][:350], c.SOUND_BITS[n] + 675, 1)}
    ours = {s.data[10 + 85 * n:][:85] for s in lib.sounds for n in layers(s.data)}
    assert not ours & theirs


def test_they_are_the_same_every_time_the_program_starts():
    ask = "import hashlib; from qs7 import practice; print(hashlib.sha256(b''.join(practice.sounds())).hexdigest())"
    seen = {subprocess.run([sys.executable, "-c", ask], cwd=ROOT, capture_output=True, text=True).stdout for _ in range(2)}
    assert len(seen) == 1 and len(seen.pop().strip()) == 64


# --- the simulated QS7 holds the same

class Panel:
    def __init__(self):
        self.heard = []
        self.sim = SimPort(real=True, stored=practice.sounds())
        self.sim.start(self.heard.append)

    def ask(self, *message):
        self.sim.send(c.sysex(*message))
        return c.data_of(self.heard[-1])


def test_the_simulated_qs7_and_the_library_agree_byte_for_byte(lib):
    p = Panel()
    for s in lib.sounds:
        p.sim.send(bytes([0xB1, 0, s.bank]))
        p.sim.send(bytes([0xC1, s.number]))
        assert p.ask(c.ASK_EDIT_PROGRAM, 0) == s.data, s.name
        if s.bank == 0:
            assert p.ask(c.ASK_USER_PROGRAM, s.number) == s.data


def test_a_part_gets_the_librarys_sound(lib):
    p = Panel()
    mix = c.put(p.ask(c.ASK_MIX, 100), c.CHANNEL_BITS[4], 11, 3 << 7 | 123)
    p.sim.send(c.dump(c.MIX, 100, mix))
    assert p.ask(c.ASK_EDIT_PROGRAM, 5) == lib.get(3, 123).data


def test_a_practice_backup_brings_back_the_same_user_sounds(lib, tmp_path):
    p = Panel()
    p.sim.send(c.sysex(c.ASK_ALL))
    (tmp_path / "a.syx").write_bytes(b"".join(p.heard))
    assert read_user_bank(tmp_path / "a.syx") == [s.data for s in lib.find(bank=0)]


def test_favorites_work_in_practice_too(tmp_path):
    mine = practice.library(tmp_path)
    mine.toggle_favorite(mine.get(1, 5))
    assert practice.library(tmp_path).favorites == {(1, 5)}
