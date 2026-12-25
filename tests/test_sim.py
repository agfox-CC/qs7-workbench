"""The simulated QS7 has to behave as the real one was seen to on December 24, 2026. See the end of PROTOCOL.md."""
import pytest

import qs7.sim
from qs7 import codec as c
from qs7.sim import SOUNDS, SimPort

BANK, NUMBER, ENABLE = (c.find_field("mix_channel", *f) for f in (("Program", "Bank"), ("Program", "Number"), ("Level", "Enable")))
VOLUME, CUTOFF = c.find_field("mix_channel", "Level", "Volume"), c.find_field("sound", "Filter", "Frequency")


class Bench:
    """Somebody on the other end of the cable."""

    def __init__(self, **options):
        self.heard, self.time = [], 0.0
        self.sim = SimPort(real=True, now=lambda: self.time, **options)
        self.sim.start(self.heard.append)
        self.send(c.sysex(c.SELECT_MODE, 1))

    def send(self, *messages):
        for m in messages:
            self.sim.send(m)

    def program(self, slot):
        self.send(c.sysex(c.ASK_EDIT_PROGRAM, slot))
        return c.data_of(self.heard[-1])

    def mix(self):
        self.send(c.sysex(c.ASK_MIX, 100))
        return c.data_of(self.heard[-1])


def edited(program):
    return c.put(program, c.SOUND_BITS[0] + CUTOFF["bit"], 7, (c.get(program, c.SOUND_BITS[0] + CUTOFF["bit"], 7) + 1) % 99)


def with_sound(mix, channel, bank, number):
    return c.put(mix, c.CHANNEL_BITS[channel], 11, bank << 7 | number)


def test_a_mix_dump_loads_every_parts_program_again():
    b = Bench()
    mix, old = b.mix(), [b.program(slot) for slot in range(1, 17)]
    b.send(*(c.dump(c.EDIT_PROGRAM, slot, edited(p)) for slot, p in enumerate(old, 1)))
    assert [b.program(slot) for slot in range(1, 17)] == [edited(p) for p in old]
    b.send(c.dump(c.MIX, 100, with_sound(mix, 15, 1, 76)))
    assert [b.program(slot) for slot in range(1, 16)] == old[:15]
    assert c.program_name(b.program(16)) == "Tenor Solo"


def test_bank_is_pot_0_and_number_is_pot_1_and_each_loads_only_that_part():
    b = Bench()
    others = [b.program(slot) for slot in range(1, 17) if slot != 3]
    b.send(c.edit(1, 0, 0, 0, 2, channel=2))
    number = c.get(b.mix(), c.CHANNEL_BITS[2], 7)
    assert c.program_name(b.program(3)) == c.FACTORY["Preset 2"][number].rstrip()
    b.send(c.edit(1, 0, 0, 1, 9, channel=2))
    assert c.program_name(b.program(3)) == c.FACTORY["Preset 2"][9].rstrip()
    before = b.mix()
    b.send(c.edit(1, 0, 0, 2, 5, channel=2))        # pot 2 did nothing
    assert b.mix() == before and [b.program(slot) for slot in range(1, 17) if slot != 3] == others


def test_other_mix_edits_keep_edited_programs():
    b = Bench()
    own = edited(b.program(1))
    b.send(c.dump(c.EDIT_PROGRAM, 1, own), c.edit_field(1, VOLUME, 12), c.edit_field(1, ENABLE, 0), c.edit_field(1, ENABLE, 1))
    assert b.program(1) == own and c.get(b.mix(), c.CHANNEL_BITS[0] + VOLUME["bit"], 7) == 12
    b.send(c.sysex(c.SELECT_MODE, 0), c.sysex(c.SELECT_MODE, 1))
    assert b.program(1) == own


def test_the_mix_name_is_changed_a_letter_at_a_time():
    b = Bench()
    for i, letter in enumerate("House 2   "):
        b.send(c.edit(1, 6, i, 0, ord(letter) - 32))
    assert c.mix_name(b.mix()) == "House 2"


def test_mix_edits_are_ignored_in_program_mode_and_program_edits_go_to_the_program():
    b = Bench()
    mix, first, own = b.mix(), b.program(1), b.program(0)
    b.send(c.sysex(c.SELECT_MODE, 0), c.edit_field(1, VOLUME, 12), c.edit(1, 6, 0, 0, 40), c.edit_field(2, CUTOFF, 55))
    assert (b.mix(), b.program(1)) == (mix, first)
    assert b.program(0) == c.put(own, c.SOUND_BITS[0] + CUTOFF["bit"], 7, 55)


@pytest.mark.parametrize("channel", [0, 9, 15])
def test_a_program_edit_reaches_its_own_slot_in_mix_mode(channel):
    b = Bench()
    old = [b.program(slot) for slot in range(17)]
    b.send(c.edit_field(2, CUTOFF, 55, sound=3, channel=channel))
    old[channel + 1] = c.put(old[channel + 1], c.SOUND_BITS[3] + CUTOFF["bit"], 7, 55)
    assert [b.program(slot) for slot in range(17)] == old


def test_an_edit_past_the_legal_top_is_pulled_back_to_it_but_a_dump_is_not():
    b = Bench()
    b.send(c.edit_field(1, VOLUME, 127))
    assert c.get(b.mix(), c.CHANNEL_BITS[0] + VOLUME["bit"], 7) == 99
    loud = c.put(b.mix(), c.CHANNEL_BITS[0] + VOLUME["bit"], 7, 127)
    b.send(c.dump(c.MIX, 100, loud))
    assert b.mix() == loud


def test_what_is_sent_to_a_part_while_its_sound_loads_is_lost():
    b = Bench(load_time=0.3)
    mix, other = b.mix(), edited(b.program(5))
    b.send(*(c.edit(1, 0, 0, pot, value, channel=2) for pot, value in enumerate((1, 76))))
    b.time += 0.2
    b.send(c.dump(c.EDIT_PROGRAM, 3, edited(b.program(3))), c.dump(c.EDIT_PROGRAM, 5, other))
    b.time += 0.11
    assert c.program_name(b.program(3)) == "Tenor Solo" and b.program(5) == other
    own = edited(b.program(3))
    b.send(c.dump(c.EDIT_PROGRAM, 3, own))
    b.time += 1
    assert b.program(3) == own
    b.send(c.dump(c.MIX, 100, mix), c.dump(c.EDIT_PROGRAM, 5, other))
    b.time += 0.31
    assert b.program(5) != other


def test_a_part_with_a_card_sound_and_no_card_keeps_what_it_had():
    b = Bench()
    had = b.program(4)
    b.send(c.dump(c.MIX, 100, with_sound(b.mix(), 3, 8, 12)))
    assert b.program(4) == had


@pytest.mark.skipif(not SOUNDS.exists(), reason="the factory sounds are not in the library folder")
def test_it_holds_the_real_factory_sounds():
    b, real = Bench(), SOUNDS.read_bytes()
    b.send(c.dump(c.MIX, 100, with_sound(b.mix(), 0, 3, 2)))
    assert b.program(1) == real[(2 * 128 + 2) * 350:][:350]


def test_it_still_works_without_the_factory_sounds_file(monkeypatch, tmp_path):
    monkeypatch.setattr(qs7.sim, "SOUNDS", tmp_path / "missing.bin")
    b = Bench()
    b.send(c.dump(c.MIX, 100, with_sound(b.mix(), 0, 3, 2)))
    assert c.program_name(b.program(1)) == "HousePiano"
