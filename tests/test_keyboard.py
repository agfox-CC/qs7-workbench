import threading

import pytest

from qs7 import codec as c
from qs7.keyboard import QS7, Setup, Superseded
from qs7.link import LinkError, NoReply

VOLUME = c.find_field("sound", "Level", "Volume")
DETUNE = c.find_field("sound", "Pitch", "Detune")


def test_program_switch_is_confirmed_by_name(rig):
    qs7, sim = rig()
    r = qs7.switch("prog", 1, 76)
    assert (r.ok, r.name, r.expected) == (True, "Tenor Solo", "Tenor Solo")
    assert (sim.bank, sim.number) == (1, 76)


def test_switch_sets_program_select_for_each_kind_and_only_when_needed(rig):
    qs7, sim = rig(select=2)
    qs7.switch("prog", 1, 5)
    assert sim.glob[13] == 1
    assert qs7.switch("mix", 0, 7).ok
    assert sim.glob[13] == 3
    sets = sim.edits_to("MIDI Program Select")
    qs7.switch("mix", 0, 8)
    assert sim.edits_to("MIDI Program Select") == sets


def test_sound_that_loads_slowly_is_not_reported_as_wrong(rig):
    qs7, _ = rig(stale_reads=2)
    assert qs7.switch("prog", 2, 9).ok


def test_keyboard_that_ignores_switching_is_reported_not_hidden(rig):
    qs7, _ = rig(dead=True)
    r = qs7.switch("prog", 1, 48)
    assert not r.ok and r.expected == "DeutschBas" and r.name != "DeutschBas"


def test_general_midi_mode_is_named_as_the_reason(rig):
    qs7, sim = rig(general_midi=True)
    r = qs7.switch("prog", 2, 9)
    assert not r.ok and "General MIDI" in r.note


def test_setting_changed_by_hand_on_the_keyboard_is_put_right(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    sim.glob[13] = 0
    assert qs7.switch("prog", 1, 6).ok


def test_mode_changed_by_hand_on_the_keyboard_is_put_right(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    sim.mode = 1
    assert qs7.switch("prog", 1, 6).ok


def test_user_names_come_from_the_keyboard_not_the_factory_chart(rig):
    qs7, sim = rig()
    sim.store_program(98, "Silk&Satin")
    r = qs7.switch("prog", 0, 98)
    assert r.ok and r.expected == "Silk&Satin"


def test_user_sound_stored_again_after_the_name_was_learned(rig):
    qs7, sim = rig()
    qs7.switch("prog", 0, 98)
    sim.store_program(98, "New Name")
    r = qs7.switch("prog", 0, 98)
    assert r.ok and r.name == "New Name"


def test_unknown_preset_mix_name_is_reported_as_not_checked(rig):
    qs7, _ = rig()
    qs7.preset_mixes = {}
    r = qs7.switch("mix", 2, 4)
    assert r.ok is None and r.name and r.expected is None


def test_key_shift_is_set_and_cleared(rig):
    qs7, sim = rig()
    r = qs7.switch("prog", 1, 5, key=-1)
    assert r.ok and r.key == -1 and c.signed(sim.glob[1]) == -1
    assert qs7.switch("prog", 1, 6).key == 0 and sim.glob[1] == 0


def test_key_shift_changed_by_hand_is_put_right(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    sim.glob[1] = 3
    assert qs7.switch("prog", 1, 6).key == 0
    assert sim.glob[1] == 0


@pytest.mark.parametrize("bad", [("prog", 5, 0, 0), ("prog", 1, 128, 0), ("mix", 0, 100, 0), ("prog", 1, -1, 0),
                                 ("song", 1, 1, 0), ("prog", 1, 1, 13)])
def test_out_of_range_choices_are_refused_before_anything_is_sent(rig, bad):
    qs7, sim = rig()
    before = len(sim.received)
    with pytest.raises(ValueError):
        qs7.switch(*bad)
    assert len(sim.received) == before


def test_silent_keyboard_raises_a_readable_error(rig):
    qs7, _ = rig(silent=True)
    qs7.timeout = 0.01
    with pytest.raises(NoReply, match="not answering"):
        qs7.snapshot("prog")


@pytest.mark.parametrize("kind, bank, number, select", [("prog", 1, 76, 1), ("mix", 2, 42, 3), ("prog", 0, 22, 1), ("mix", 0, 7, 3)])
def test_sound_still_changes_when_only_the_reply_cable_is_loose(rig, kind, bank, number, select):
    qs7, sim = rig(silent=True, select=2)
    qs7.timeout = 0.01
    r = qs7.switch(kind, bank, number, key=-1)
    assert r.ok is None and "not answering" in r.note
    assert (sim.glob[13], c.signed(sim.glob[1])) == (select, -1)
    assert ((sim.bank, sim.number) if kind == "prog" else (sim.mix_bank, sim.mix_number)) == (bank, number)


def test_replies_lost_after_the_change_went_out_are_not_an_error(rig):
    qs7, sim = rig()
    qs7.timeout = 0.01
    real = sim._load_program

    def load():
        real()
        sim.silent = True

    sim._load_program = load
    r = qs7.switch("prog", 1, 76)
    assert r.ok is None and r.note and (sim.bank, sim.number) == (1, 76)


def test_page_button_moved_the_keyboard_to_another_channel(rig):
    qs7, sim = rig(listen=3)
    r = qs7.switch("prog", 1, 76)
    assert r.ok and "PAGE" in r.note
    before = len(sim.received)
    assert qs7.switch("prog", 1, 5).ok
    assert not any(m[0] == 0x02 for m in sim.received[before:])
    assert sum(m[0] & 0xF0 == 0xC0 for m in sim.received[before:]) == 16       # one go, no failed try first


def test_exactly_bank_then_program_go_out_on_the_right_channel(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 76)
    assert [m for m in sim.received if m[0] != 0xF0] == [bytes([0xB1, 0, 1]), bytes([0xC1, 76])]


def test_nothing_is_asked_too_soon_after_a_change(rig):
    clock, asked, changed = [0.0], [], []
    qs7, sim = rig()
    qs7.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
    real = sim.send

    def send(m):
        if m[0] == 0xC1:
            changed.append(clock[0])
        elif changed and len(m) > 5 and m[5] in (c.ASK_EDIT_PROGRAM, c.ASK_MIX):
            asked.append(clock[0])
        real(m)

    sim.send = send
    qs7.switch("prog", 1, 76)
    assert asked[0] - changed[0] >= 0.15


def test_key_changes_with_the_new_sound_not_under_the_old_one(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 76, key=-3)
    order = ["key" if m[:8] == c.edit(0, 0, 0, 2, 0)[:8] else "sound" for m in sim.received
             if m[0] == 0xC1 or m[:8] == c.edit(0, 0, 0, 2, 0)[:8]]
    assert order[:2] == ["sound", "key"]


def test_lost_edit_is_sent_again(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    sim.ignore_edits = 1
    r = qs7.switch("prog", 1, 6, key=2)
    assert r.ok and sim.glob[1] == 2


def test_key_that_never_takes_is_reported(rig):
    qs7, sim = rig()
    sim.stubborn = {1}
    r = qs7.switch("prog", 1, 6, key=2)
    assert r.ok is False and "Master Pitch" in r.note


def test_lost_program_change_is_sent_again(rig):
    qs7, sim = rig()
    sim.ignore_changes = 1
    assert qs7.switch("prog", 1, 76).ok


def test_two_sounds_with_one_name_are_not_claimed_as_proven(rig):
    qs7, _ = rig()
    assert qs7.switch("prog", 1, 15).ok
    r = qs7.switch("prog", 4, 108)
    assert r.name == "Kalimba" and r.ok is None and "same name" in r.note
    assert qs7.switch("prog", 4, 108).ok is True    # the same sound again is not in doubt


def test_newer_choice_cuts_a_snapshot_short(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    real, results = sim.send, []

    def send(m):
        if m[:6] == c.sysex(c.ASK_EDIT_PROGRAM, 1)[:6] and not results:
            results.append(None)
            t = threading.Thread(target=lambda: results.append(qs7.switch("prog", 1, 5)))
            t.start()
            while qs7.newest == before:
                pass
            results.append(t)
        real(m)

    before = qs7.newest
    sim.send = send
    with pytest.raises(Superseded):
        qs7.snapshot("mix")
    results[1].join(5)
    assert results[2].ok


def test_older_presses_are_skipped_not_played(rig):
    qs7, sim = rig()
    results, threads = {}, []
    with qs7.link.exclusive:
        for n in (5, 6, 7):
            before = qs7.newest
            threads.append(threading.Thread(target=lambda n=n: results.__setitem__(n, qs7.switch("prog", 1, n))))
            threads[-1].start()
            while qs7.newest == before:
                pass
    for t in threads:
        t.join(5)
    assert results[7].ok and results[5].skipped and results[6].skipped
    assert [m[1] for m in sim.received if m[0] == 0xC1] == [7]


def test_snapshot_taken_while_the_panel_changes_the_sound_is_not_a_mixture(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    real, done = sim.send, []

    def send(m):
        if m[:7] == c.sysex(c.ASK_EDIT_PROGRAM, 2)[:7] and not done:
            done.append(1)
            sim.mix_number = 7
            sim._load_mix()
        real(m)

    sim.send = send
    snap = qs7.snapshot("mix")
    sim.send = real
    assert snap.name == "My Mix 07" and not qs7.changes(snap, qs7.snapshot("mix"))


def test_program_changes_are_listed_old_to_new_and_undone(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    old = c.get(sim.edit[0], c.SOUND_BITS[1] + DETUNE["bit"], 8) - 99
    qs7.link.send(c.edit_field(2, DETUNE, -5, sound=1))
    changes = qs7.changes(base, qs7.snapshot("prog"))
    assert [(x.where, x.name, x.new) for x in changes] == [("Sound 2 Pitch", "Detune", "-5")]
    assert changes[0].old == c.shown(DETUNE, old + 99)
    assert qs7.undo(changes[0], base)
    assert qs7.changes(base, qs7.snapshot("prog")) == []


def test_mix_changes_name_the_channel_and_undo(rig):
    qs7, _ = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    qs7.link.send(c.edit_field(1, c.find_field("mix_channel", "Level", "Volume"), 70, channel=1))
    qs7.link.send(c.edit_field(2, VOLUME, 12, sound=0, channel=1))
    changes = qs7.changes(base, qs7.snapshot("mix"))
    assert [(x.where, x.name, x.new) for x in changes] == [("Channel 2 Level", "Volume", "70"),
                                                          ("Channel 2 Sound 1 Level", "Volume", "12")]
    assert all(qs7.undo(x, base) for x in changes)
    assert qs7.changes(base, qs7.snapshot("mix")) == []


def test_a_channel_turned_on_since_the_snapshot_is_listed_once_and_does_not_crash(rig):
    qs7, _ = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    qs7.link.send(c.edit_field(1, c.find_field("mix_channel", "Level", "Enable"), 1, channel=5))
    changes = qs7.changes(base, qs7.snapshot("mix"))
    assert [(x.where, x.name, x.old) for x in changes] == [("Channel 6 Level", "Enable", "Off"),
                                                          ("Channel 6 Program", "Sound", "was off, not read")]
    assert qs7.undo(changes[0], base) and qs7.changes(base, qs7.snapshot("mix")) == []


def test_different_sound_is_one_line_not_hundreds(rig):
    qs7, _ = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    qs7.switch("prog", 1, 6)
    changes = [x for x in qs7.changes(base, qs7.snapshot("prog")) if x.where == "Program"]
    assert len(changes) == 1 and (changes[0].old, changes[0].new) == ("Rayz Roadz", c.FACTORY["Preset 1"][6])


def test_effects_and_global_changes_are_seen_and_all_undone_at_once(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    sim.effects[0] = bytes(65)
    sim.send(c.edit_field(0, c.global_field("Master Tune"), -12))        # as he does on the QS7. The program itself may not
    qs7.link.send(c.edit_field(2, VOLUME, 3))
    assert {x.where for x in qs7.changes(base, qs7.snapshot("prog"))} == {"Effects", "Global", "Sound 1 Level"}
    assert qs7.restore(base) == []


def test_restore_puts_back_a_mix_with_its_programs(rig):
    qs7, _ = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    qs7.link.send(c.edit_field(1, c.find_field("mix_channel", "Level", "Enable"), 0, channel=1))
    qs7.link.send(c.edit_field(2, VOLUME, 12, sound=0, channel=0))
    assert qs7.changes(base, qs7.snapshot("mix"))
    assert qs7.restore(base) == []


def test_backup_is_complete_and_never_replaces_a_file(rig, tmp_path):
    qs7, sim = rig()
    sim.store_program(98, "Silk&Satin")
    path = tmp_path / "b.syx"
    counts = qs7.backup(path)
    assert counts == {0x00: 128, 0x0E: 100, 0x06: 128, 0x0A: 1}
    assert len(path.read_bytes()) == 79479 and qs7.link.listeners == []
    parts = c.split_syx(path.read_bytes())
    assert all(c.intact(m) for m in parts)
    assert [c.program_name(c.data_of(m)) for m in parts[:128]] == [n.rstrip() for n in sim.user_names]
    assert [c.mix_name(c.data_of(m)) for m in parts[128:228]] == [f"My Mix {n:02}" for n in range(100)]
    assert c.data_of(parts[-1]) == bytes(sim.glob)
    with pytest.raises(FileExistsError):
        qs7.backup(path)


def test_incomplete_backup_is_an_error_and_leaves_no_file_with_the_good_name(rig, tmp_path):
    qs7, _ = rig(lose_in_backup=40)
    qs7.timeout = 0.01
    with pytest.raises(LinkError, match="incomplete"):
        qs7.backup(tmp_path / "b.syx")
    assert not (tmp_path / "b.syx").exists()


@pytest.mark.parametrize("listen, select", [(2, 2), (5, 0), (16, 1), (1, 3)])
def test_find_setup_works_out_the_channel(rig, listen, select):
    qs7, sim = rig(setup=Setup(channel=9), listen=listen, select=select)
    found = qs7.find_setup()
    assert (found.channel, found.program_select, found.mix_select) == (listen, 1, listen + 1)
    assert qs7.switch("prog", 1, 5).ok and qs7.switch("mix", 0, 5).ok


def test_find_setup_admits_failure_and_puts_program_select_back(rig):
    qs7, sim = rig(dead=True, select=2)
    assert qs7.find_setup() is None
    assert sim.glob[13] == 2


def test_find_setup_that_fails_leaves_the_program_as_it_was(rig):
    qs7, sim = rig(setup=Setup(2, 1, 3), general_midi=True, select=2)
    assert qs7.find_setup() is None
    assert qs7.setup == Setup(2, 1, 3) and sim.glob[13] == 2


def test_find_setup_cut_off_puts_program_select_back(rig):
    qs7, sim = rig(setup=Setup(2, 1, 3), select=2)
    qs7.sound_name = lambda kind: (_ for _ in ()).throw(KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        qs7.find_setup()
    assert qs7.setup == Setup(2, 1, 3) and sim.glob[13] == 2


def test_undo_refuses_after_another_sound_was_picked_on_the_panel(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    qs7.link.send(c.edit_field(2, VOLUME, 12))
    change = qs7.changes(base, qs7.snapshot("prog"))[0]
    sim.bank, sim.number = 2, 9
    sim._load_program()
    now = sim.edit[0]
    assert qs7.undo(change, base) is False
    assert sim.edit[0] == now


def test_undo_goes_to_the_right_sound_if_the_panel_was_put_in_mix_mode(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    qs7.link.send(c.edit_field(2, VOLUME, 12))
    change = qs7.changes(base, qs7.snapshot("prog"))[0]
    sim.mode, mix_program = 1, sim.edit[1]
    assert qs7.undo(change, base) is True
    assert sim.edit[1] == mix_program


def test_restore_carries_on_when_one_global_setting_will_not_go_back(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    qs7.link.send(c.edit_field(2, VOLUME, 12))
    sim.glob[3] = 20
    sim.stubborn = {3}
    assert [(x.where, x.name) for x in qs7.restore(base)] == [("Global", "Keyboard Scaling")]


def test_backup_that_cannot_be_written_leaves_nothing_behind(rig, tmp_path, monkeypatch):
    import os
    qs7, _ = rig()
    monkeypatch.setattr(os, "fsync", lambda f: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(OSError):
        qs7.backup(tmp_path / "b.syx")
    assert list(tmp_path.iterdir()) == []


def test_unknown_sound_that_loads_slowly_is_not_reported_by_the_old_name(rig):
    qs7, _ = rig(stale_reads=2)
    qs7.preset_mixes = {}
    qs7.switch("mix", 0, 7)
    assert qs7.switch("mix", 2, 4).name == "P2 Mix 04"


def test_setup_is_saved_and_loaded(tmp_path):
    Setup(channel=5, mix_select=6).save(tmp_path / "s.json")
    assert Setup.load(tmp_path / "s.json") == Setup(channel=5, mix_select=6)
    assert Setup.load(tmp_path / "missing.json") == Setup()


def test_incoming_messages_are_described_with_the_qs7s_own_slider_names():
    from qs7.keyboard import describe
    glob = bytes([0] * 7 + [12, 13, 91, 93, 7, 4] + [0] * 7)
    assert describe(bytes([0xB1, 13, 90]), glob) == "Channel 2: Slider B moved to 90"
    assert describe(bytes([0xB1, 1, 9]), glob) == "Channel 2: Mod wheel moved to 9"
    assert describe(bytes([0x91, 60, 100]), glob) == "Channel 2: Note C3 on, velocity 100"
    assert describe(bytes([0xB1, 0, 2]), glob) == "Channel 2: Bank Preset 2 chosen"
    assert describe(bytes([0xC1, 5]), glob) == "Channel 2: Sound number 005 chosen"


def test_saving_the_setup_keeps_the_previous_one(tmp_path):
    Setup(channel=5).save(tmp_path / "s.json")
    Setup(channel=6).save(tmp_path / "s.json")
    assert Setup.load(tmp_path / "s.json.bak").channel == 5


def test_undo_and_restore_admit_it_when_the_keyboard_did_not_take_them(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    qs7.link.send(c.edit_field(2, VOLUME, 12))
    change = qs7.changes(base, qs7.snapshot("prog"))[0]
    sim.ignore_edits = 1
    assert qs7.undo(change, base) is False
    sim.ignore_edits = 99
    assert [x.name for x in qs7.restore(base)] == ["Volume"]


def test_undo_refuses_when_that_mix_channel_was_turned_off(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    qs7.link.send(c.edit_field(2, VOLUME, 12, channel=1))
    change = qs7.changes(base, qs7.snapshot("mix"))[0]
    qs7.link.send(c.edit_field(1, c.find_field("mix_channel", "Level", "Enable"), 0, channel=1))
    assert qs7.undo(change, base) is False


def test_mix_effects_are_compared_and_put_back_in_their_own_slot(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    base, before = qs7.snapshot("mix"), list(sim.effects)
    sim.effects[1] = bytes(65)
    assert [x.where for x in qs7.changes(base, qs7.snapshot("mix"))] == ["Effects"]
    assert qs7.restore(base) == [] and sim.effects == before


def test_restore_goes_back_to_the_right_mode(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    sim.mode = 0
    qs7.restore(base)
    assert sim.mode == 1


def test_different_mix_does_not_hide_a_global_change(rig):
    qs7, sim = rig()
    qs7.switch("mix", 0, 3)
    base = qs7.snapshot("mix")
    qs7.switch("mix", 0, 4)
    sim.send(c.edit_field(0, c.global_field("Master Tune"), 20))
    changes = {(x.where, x.name) for x in qs7.changes(base, qs7.snapshot("mix"))}
    assert ("Mix", "Sound") in changes and ("Global", "Master Tune") in changes


def test_drum_sounds_and_unlisted_bits_are_not_passed_over(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    sim.edit[0] = c.put(sim.edit[0], c.SOUND_BITS[2], 1, 1)
    base = qs7.snapshot("prog")
    good = sim.edit[0]
    for bit, where in ((c.SOUND_BITS[2] + 40, "Sound 3"), (c.SOUND_BITS[0] + 678, "Sound 1"), (2, "Program")):
        sim.edit[0] = c.put(good, bit, 1, 1 - c.get(good, bit, 1))
        assert [x.where for x in qs7.changes(base, qs7.snapshot("prog"))] == [where]
    sim.edit[0] = c.put(good, c.SOUND_BITS[1], 1, 1)
    assert [(x.name, x.old, x.new) for x in qs7.changes(base, qs7.snapshot("prog"))] == [("Sound Type", "Keyboard", "Drum")]


def test_every_listed_setting_can_be_changed_seen_and_undone(rig):
    qs7, sim = rig()
    for kind, tables in (("prog", (("sound", 2),)), ("mix", (("mix_channel", 1), ("mix_common", 1)))):
        qs7.switch(kind, 0, 3)
        base = qs7.snapshot(kind)
        for table, mode in tables:
            for f in c.LAYOUT[table]:
                if f["name"] in ("Sound Type", "Enable"):
                    continue
                data, start = (base.programs[0], c.SOUND_BITS[1]) if table == "sound" else (base.mix, c.CHANNEL_BITS[1] if table == "mix_channel" else 0)
                raw = c.get(data, start + f["bit"], f["bits"])
                new = raw - 1 if raw else 1
                qs7.link.send(c.edit_field(mode, f, new + min(f["offset"], 0), sound=1 if mode == 2 else 0, channel=0 if mode == 2 else 1))
                changes = qs7.changes(base, qs7.snapshot(kind))
                assert [(x.name, x.old, x.new) for x in changes] == [(f["name"], c.shown(f, raw), c.shown(f, new))], f
                assert qs7.undo(changes[0], base), f


@pytest.mark.parametrize("kind, bank, number", [("prog", 1, 5), ("mix", 0, 3)])
def test_moving_a_slider_does_not_spoil_a_snapshot(rig, kind, bank, number):
    qs7, sim = rig()
    qs7.switch(kind, bank, number)
    real, level = sim.send, [0]
    volume = c.find_field("mix_channel", "Level", "Volume")

    def send(m):
        level[0] = (level[0] + 1) % 90
        sim.edit[0] = c.put(sim.edit[0], c.SOUND_BITS[0] + VOLUME["bit"], 7, level[0])
        sim.mix = c.put(sim.mix, c.CHANNEL_BITS[0] + volume["bit"], 7, level[0])
        real(m)

    sim.send = send
    assert qs7.snapshot(kind).kind == kind


@pytest.mark.parametrize("key", [-12, 12])
def test_a_whole_octave_either_way_is_allowed(rig, key):
    qs7, sim = rig()
    assert qs7.switch("prog", 1, 5, key=key).ok and c.signed(sim.glob[1]) == key


@pytest.mark.parametrize("key", [-13, 13])
def test_more_than_an_octave_is_refused(rig, key):
    qs7, sim = rig()
    with pytest.raises(ValueError):
        qs7.switch("prog", 1, 5, key=key)


def test_a_global_setting_without_a_name_is_still_reported(rig):
    qs7, sim = rig()
    qs7.switch("prog", 1, 5)
    base = qs7.snapshot("prog")
    byte = min(set(range(20)) - {f["byte"] for f in c.LAYOUT["global"]})
    sim.glob[byte] ^= 1
    changes = qs7.changes(base, qs7.snapshot("prog"))
    assert [(x.where, x.name) for x in changes] == [("Global", f"Setting {byte}, not in our tables")]


def test_find_setup_wants_more_than_one_lucky_landing(rig):
    qs7, sim = rig()
    real = sim._program_change
    sim._program_change = lambda channel, number: real(channel, number) if 20 <= number < 36 else None
    assert qs7.find_setup() is None
