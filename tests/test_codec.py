import json

import pytest

from conftest import ROOT
from qs7 import codec as c

VEC = json.loads((ROOT / "reference/test_vectors.json").read_text(encoding="utf-8"))
BACKUPS = sorted((ROOT / "backups").glob("QS7-backup-*.syx"))


@pytest.mark.parametrize("v", VEC["pack"], ids=lambda v: f"{v['length']} bytes")
def test_pack_and_unpack(v):
    data, packed = bytes.fromhex(v["data"]), bytes.fromhex(v["packed"])
    assert c.pack(data) == packed
    assert c.unpack(packed, len(data)) == data


@pytest.mark.parametrize("v", VEC["edit"], ids=lambda v: v["what"])
def test_edit_messages(v):
    made = c.edit(v["mode"], v["func"], v["page"], v["pot"], v["value"], v["sound_index"], v["channel_index"])
    assert made == bytes.fromhex(v["message"])


def test_whole_program_decodes():
    data = c.data_of(bytes.fromhex(VEC["program"]["message"]))
    assert c.program_name(data) == VEC["program"]["name"].rstrip()
    for start, fields in zip(c.SOUND_BITS, VEC["program"]["sounds"]):
        for field, want in zip(c.LAYOUT["sound"], fields):
            raw = c.get(data, start + field["bit"], field["bits"])
            assert (raw, c.shown(field, raw)) == (want["raw"], want["shown"]), field["name"]


def test_mix_channels_decode():
    data = c.data_of(bytes.fromhex(VEC["mix"]["message"]))
    assert c.mix_name(data) == VEC["mix"]["name"].rstrip()
    for channel in VEC["mix"]["channels"]:
        for field, want in zip(c.LAYOUT["mix_channel"], channel["fields"]):
            raw = c.get(data, c.CHANNEL_BITS[channel["channel"] - 1] + field["bit"], field["bits"])
            assert (raw, c.shown(field, raw)) == (want["raw"], want["shown"]), field["name"]


def test_message_sizes_match_the_protocol_notes():
    assert c.MESSAGE_SIZE == {0x00: 408, 0x02: 408, 0x06: 83, 0x08: 83, 0x0A: 31, 0x0E: 166}


def test_put_changes_only_its_own_bits():
    data = bytes(range(100, 120))
    changed = c.put(data, 13, 7, 0x55)
    assert c.get(changed, 13, 7) == 0x55
    assert c.put(changed, 13, 7, c.get(data, 13, 7)) == data


def test_names_are_written_and_read_back():
    assert c.program_name(c.put_name(bytes(350), c.PROGRAM_NAME_BIT, "Rockin' B3")) == "Rockin' B3"


def test_damaged_messages_are_noticed():
    good = c.dump(c.GLOBAL, 0, bytes(20))
    assert c.intact(good)
    assert not c.intact(good[:-3] + b"\xF7")
    assert not c.intact(good[:10] + b"\x90" + good[11:])


def test_an_unfinished_message_in_a_file_does_not_crash():
    good = c.dump(c.GLOBAL, 0, bytes(20))
    assert c.split_syx(good + good[:9]) == [good, good[:9]]


def test_the_wrong_chart_name_found_on_the_real_keyboard_is_fixed():
    assert c.FACTORY["GenMIDI"][101] == "Goblins"


@pytest.mark.skipif(not BACKUPS, reason="no backup file here")
def test_real_backup_survives_unpack_and_repack():
    messages = c.split_syx(BACKUPS[0].read_bytes())
    assert len(messages) == 357
    for m in messages:
        assert c.intact(m)
        assert c.dump(m[5], m[6], c.data_of(m)) == m


@pytest.mark.skipif(not (ROOT / "library/factory-sounds.bin").exists(), reason="needs the sounds of a real QS7")
def test_unused_bits_of_a_drum_layer_do_not_count():
    """The real QS7 changed these bits, and only these, in all 22 drum kits sent to it on December 24, 2026."""
    from qs7.library import Library
    kit, bass = (Library.load(c.ROOT).get(*at).data for at in ((3, 123), (0, 43)))
    drum = c.SOUND_BITS[0]
    assert c.get(kit, drum, 1) == 1
    other = c.put(c.put(kit, drum + 660, 20, 0xFFFFF), drum + 649, 11, 5)
    assert other != kit and c.heard(other) == c.heard(kit)
    assert c.heard(c.put(kit, drum + 648, 1, 1 - c.get(kit, drum + 648, 1))) != c.heard(kit)      # the layer's on switch counts
    assert c.heard(bass)[:10] == bass[:10] and c.heard(bass) == c.heard(c.put(bass, c.SOUND_BITS[1] + 676, 4, 9))
    assert c.heard(c.put(bass, c.SOUND_BITS[1] + 675, 1, 0)) != c.heard(bass)
