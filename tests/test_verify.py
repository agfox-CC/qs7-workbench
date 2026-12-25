from qs7 import verify


def test_reading_preset_mixes_leaves_the_keyboard_ready_for_programs(rig):
    qs7, sim = rig()
    verify.presets(qs7, "mix", [1], 0, 3)
    assert (sim.mode, sim.glob[13]) == (0, 1)


def test_interrupted_edit_check_does_not_leave_the_keyboard_out_of_tune(rig, monkeypatch):
    qs7, sim = rig()
    real = verify.compare

    def stop_when_shifted(a, b):
        if b.glob[1]:
            raise KeyboardInterrupt
        return real(a, b)

    monkeypatch.setattr(verify, "compare", stop_when_shifted)
    ok, lines = verify.edits(qs7)
    assert not ok and "Stopped" in lines[-1]
    assert sim.glob[1] == 0


def test_two_neighbours_with_the_same_name_are_both_recorded(rig):
    qs7, sim = rig()
    qs7.preset_mixes = {}
    import qs7.sim as s
    real, s._mix_name = s._mix_name, lambda bank, n: "Twin" if n in (4, 5) else f"Mix {n:02}"
    try:
        ok, _, found = verify.presets(qs7, "mix", [1], 3, 6)
    finally:
        s._mix_name = real
    assert ok and found["Preset 1"] == {3: "Mix 03", 4: "Twin", 5: "Twin", 6: "Mix 06"}


def test_checks_leave_the_settings_as_they_were_found(rig):
    for check in (lambda q: verify.presets(q, "mix", [1], 0, 2), lambda q: verify.presets(q, "prog", [1], 0, 2), verify.edits):
        qs7, sim = rig(select=2)
        sim.glob[1] = 0xFF
        check(qs7)
        assert (sim.glob[13], sim.glob[1]) == (2, 0xFF)


def test_general_midi_stops_the_mix_reading_instead_of_recording_wrong_names(rig):
    qs7, _ = rig(general_midi=True)
    qs7.preset_mixes = {}
    ok, lines, found = verify.presets(qs7, "mix", [1, 2], 0, 3)
    assert not ok and found == {} and "General MIDI" in lines[-1]


def test_mixes_that_do_not_switch_are_not_recorded(rig):
    qs7, _ = rig(dead=True)
    qs7.preset_mixes = {}
    ok, _, found = verify.presets(qs7, "mix", [1], 1, 3)
    assert not ok and found == {}


def test_slow_mix_is_recorded_under_its_own_number(rig):
    qs7, _ = rig(stale_reads=2)
    qs7.preset_mixes = {}
    ok, _, found = verify.presets(qs7, "mix", [1], 0, 2)
    assert ok and found == {"Preset 1": {0: "P1 Mix 00", 1: "P1 Mix 01", 2: "P1 Mix 02"}}


def test_a_check_cut_short_keeps_what_it_had(rig):
    qs7, sim = rig()
    qs7.timeout = 0.01
    real = sim._load_program

    def load():
        real()
        sim.silent = sim.number == 4

    sim._load_program = load
    ok, lines, found = verify.presets(qs7, "prog", [1], 0, 9)
    assert not ok and len(found["Preset 1"]) == 4 and "Stopped" in lines[-1]


def test_edit_check_uses_channels_that_are_on(rig):
    from qs7 import codec as c
    import qs7.sim as s
    enable = c.find_field("mix_channel", "Level", "Enable")
    real = s.make_mix

    def only_channels_4_and_6(name):
        data = real(name)
        for ch, start in enumerate(c.CHANNEL_BITS):
            data = c.put(data, start + enable["bit"], 1, int(ch in (3, 5)))
        return data

    s.make_mix = only_channels_4_and_6
    try:
        qs7, _ = rig()
        ok, lines = verify.edits(qs7)
    finally:
        s.make_mix = real
    assert ok, lines


def test_a_wrong_name_is_listed_and_fails_the_check(rig):
    qs7, _ = rig()
    real = qs7.expected_name
    qs7.expected_name = lambda kind, bank, n, **k: "Wrong" if n == 12 else real(kind, bank, n, **k)
    ok, lines, _ = verify.presets(qs7, "prog", [3], 10, 19)
    assert not ok and lines[0] == "9 of 10 match." and "Preset 3 012" in lines[1]


def test_edit_that_moves_something_else_fails_the_check(rig):
    from qs7 import codec as c
    qs7, sim = rig()
    detune, real = c.find_field("sound", "Pitch", "Detune"), sim._edit

    def edit(m):
        real(m)
        if m[6] >> 5 == 2:
            sim.edit[0] = c.put(sim.edit[0], c.SOUND_BITS[3] + detune["bit"], 8, 3)

    sim._edit = edit
    ok, lines = verify.edits(qs7)
    assert not ok and any("FAIL" in line for line in lines)


def test_user_bank_lists_only_his_own_sounds_and_all_mixes(rig):
    qs7, sim = rig()
    sim.store_program(98, "Silk&Satin")
    ok, lines = verify.user_bank(qs7)
    assert ok and lines[0].startswith("128 User programs read, 127") and "Silk&Satin" in lines[1] and lines[2] == "User mixes:"
    assert len(lines) == 103


def test_putting_everything_back_fails_the_check_when_it_does_not_take(rig):
    qs7, sim = rig()
    real = sim.send
    sim.send = lambda m: None if m[0] == 0xF0 and m[5] == 0x02 else real(m)     # edit buffers sent back get lost
    ok, lines = verify.edits(qs7)
    back = [line for line in lines if "Put everything back" in line]
    assert not ok and len(back) == 2 and all("FAIL" in line for line in back)


def test_edit_that_drags_another_setting_along_fails_even_when_both_go_back(rig):
    from qs7 import codec as c
    qs7, sim = rig()
    volume, real = c.find_field("sound", "Level", "Volume")["bit"], sim._edit
    first, last = c.SOUND_BITS[0] + volume, c.SOUND_BITS[3] + volume

    def edit(m):
        before = c.get(sim.edit[0], first, 7), c.get(sim.edit[0], last, 7)
        home.setdefault(sim.number, before)
        real(m)
        moved = c.get(sim.edit[0], first, 7) != home[sim.number][0]
        sim.edit[0] = c.put(sim.edit[0], last, 7, home[sim.number][1] ^ int(moved))

    home, sim._edit = {}, edit
    ok, lines = verify.edits(qs7)
    line = next(x for x in lines if "Sound 1 Level Volume to 50" in x)
    assert not ok and "FAIL" in line and ". Undone" in line
