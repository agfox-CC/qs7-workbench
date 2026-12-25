"""The first start with somebody's own QS7, on the simulated one. What it holds are our practice sounds, never Alesis' own."""
import pytest

from fake_ports import FakePorts
from qs7 import codec as c, firsttime, practice
from qs7.firsttime import FirstTime, Step, Stopped, Trouble, What
from qs7.keyboard import Setup
from qs7.library import Library, factory_file
from qs7.link import LinkError, check_safe
from qs7.sim import SimPort

THEIRS = practice.sounds()
WHOLE = b"".join(THEIRS[128:])


def renamed(which=lambda i: True, name=lambda i: f"Other {i:03}"):
    """The sounds of another keyboard of the family, with other names."""
    return [c.put_name(p, c.PROGRAM_NAME_BIT, name(i)) if i >= 128 and which(i - 128) else p for i, p in enumerate(THEIRS)]


def qs7(stored=THEIRS, **options):
    return SimPort(real=True, stored=stored, **options)


class Try:
    """A folder, a simulated QS7 on some adapter, and the first start. ready: how many sounds an earlier try has read."""

    def __init__(self, home, sim=None, ports=None, ready=0):
        self.home, self.sim = home, sim or qs7()
        self.ports, self.seen, self.at = ports or FakePorts.one(self.sim), [], {}
        if ready:
            self.kept.parent.mkdir(parents=True, exist_ok=True)
            self.kept.write_bytes(WHOLE[:ready * 350])
        self.first = FirstTime(home, self.ports, sleep=lambda s: None, wait=.02)
        self.first.timeout = .03

    @property
    def kept(self):
        return self.home / "library" / "factory-sounds.part"

    @property
    def result(self):
        path = factory_file(self.home)
        return path.read_bytes() if path.exists() else None

    @property
    def backups(self):
        return sorted((self.home / "backups").glob("*.syx"))

    def when(self, true, do):
        """Do this the first time the progress is like that."""
        self.at[true] = do
        return self

    def run(self):
        def say(progress):
            self.seen.append(progress)
            for true in [t for t in self.at if t(progress)]:
                self.at.pop(true)()
        return self.first.run(say)

    def fails(self, what=None):
        with pytest.raises(Trouble) as e:
            self.run()
        assert what in (None, e.value.what), e.value
        return e.value


def held(sim):
    """Everything in its temporary memory, and its settings."""
    return (sim.mode, {slot: c.heard(p) for slot, p in sim.edit.items()}, sim.mix, list(sim.effects), bytes(sim.glob))


def busy_player(sim, mode):
    """In the middle of something: an edited program, an edited mix with an edited sound in a part that is off, and settings of his own."""
    cutoff = c.find_field("sound", "Filter", "Frequency")
    sim._arriving.clear()
    sim.mode = 0
    sim.glob[13] = 1
    for m in (bytes([0xB0 | sim.listen - 1, 0, 3]), bytes([0xC0 | sim.listen - 1, 123]), c.edit_field(2, cutoff, 17), c.sysex(c.SELECT_MODE, 1),
              c.edit_field(1, c.find_field("mix_channel", "Level", "Volume"), 61, channel=1), c.edit_field(2, cutoff, 18, channel=0),
              c.edit_field(2, cutoff, 19, channel=9), c.sysex(c.SELECT_MODE, mode)):
        sim.send(m)
    sim.glob[13], sim.glob[1], sim.glob[3] = 5, 0xFD, 40
    sim.received.clear()
    return held(sim)


def switches(sim):
    return sum(m[0] & 0xF0 == 0xC0 for m in sim.received)


# --- when all goes well

def test_all_512_sounds_and_the_user_bank_are_there_afterwards(tmp_path):
    t = Try(tmp_path)
    t.run()
    assert t.result == WHOLE and not t.kept.exists()
    lib = Library.load(tmp_path)
    assert [s.data for s in lib.sounds] == list(THEIRS) and lib.user_from.startswith("the backup of ")
    assert len(t.backups) == 1 and t.backups[0].name.startswith("QS7-backup-2")


@pytest.mark.parametrize("listen, select", [(1, 1), (1, 2), (2, 1), (16, 0)])
def test_the_channel_and_the_adapter_are_worked_out_and_kept(tmp_path, listen, select):
    t = Try(tmp_path, qs7(listen=listen, select=select), ready=505)
    t.run()
    assert Setup.load(tmp_path / "config.json") == Setup(listen, 1, listen + 1, ("UM-ONE 0", "UM-ONE 1"))
    assert t.result == WHOLE


def test_only_questions_sound_changes_and_temporary_memory(tmp_path):
    t = Try(tmp_path, ready=500)
    busy_player(t.sim, 1)
    t.run()
    kinds = {m[5] if m[0] == 0xF0 else m[0] & 0xF0 for m in t.sim.received}
    assert kinds <= {c.ASK_USER_PROGRAM, c.ASK_EDIT_PROGRAM, c.ASK_EDIT_EFFECTS, c.ASK_GLOBAL, c.ASK_ALL, c.ASK_MIX, c.SELECT_MODE, c.EDIT,
                     c.EDIT_PROGRAM, c.EDIT_EFFECTS, c.MIX, 0xB0, 0xC0}
    assert all(m[6] == 100 for m in t.sim.received if m[:6] == c.HEADER + bytes([c.MIX]))
    for m in t.sim.received:
        check_safe(m)


@pytest.mark.parametrize("mode", [0, 1])
def test_the_qs7_is_as_it_was_afterwards(tmp_path, mode):
    t = Try(tmp_path, ready=505)
    before = busy_player(t.sim, mode)
    t.run()
    assert held(t.sim) == before


def test_the_number_in_the_display_is_the_one_from_before_too(tmp_path):
    """A dump brings a sound back, but not its number."""
    t = Try(tmp_path, ready=505)
    t.sim.bank, t.sim.number = 3, 123
    t.sim._load_program()
    t.run()
    assert (t.sim.bank, t.sim.number) == (3, 123)


def test_a_sound_of_his_own_in_the_user_bank_comes_back(tmp_path):
    own = [c.put_name(p, c.PROGRAM_NAME_BIT, f"Mine {i}") for i, p in enumerate(THEIRS[:128])]
    t = Try(tmp_path, qs7(own + list(THEIRS[128:])), ready=505)
    t.sim.number = 40
    t.sim._load_program()
    before = held(t.sim)
    t.run()
    assert held(t.sim) == before and c.program_name(t.sim.edit[0]) == "Mine 40"


def test_what_was_on_it_is_on_the_disk_before_anything_is_changed(tmp_path):
    t = Try(tmp_path, ready=505)
    before = busy_player(t.sim, 1)
    t.when(lambda p: p.step is Step.CHANNEL, lambda: files.extend((tmp_path / "backups" / "before").glob("*.syx")))
    files = []
    t.run()
    parts = c.split_syx(files[0].read_bytes())
    assert [(m[5], m[6]) for m in parts] == [(2, 0), (8, 0), (14, 100), *((2, n) for n in range(1, 17)), (8, 1)]
    assert c.data_of(parts[2]) == before[2] and c.heard(c.data_of(parts[12])) == before[1][10]


def test_after_a_stop_the_bar_does_not_jump_ahead(tmp_path):
    """Putting back comes after all the sounds, so the bar went to 88 percent with 67 sounds read."""
    t = Try(tmp_path, ready=60)
    t.when(lambda p: p.count == 67, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    back = [p for p in t.seen if p.step is Step.RETURNING]
    stopped_at = max(p.done for p in t.seen if p.step is Step.SOUNDS)
    assert back and all(p.done == stopped_at < .3 and p.seconds <= Step.RETURNING.seconds for p in back)


def test_how_long_the_rest_takes_is_known_before_it_begins(tmp_path):
    minutes = lambda ready: Try(tmp_path / str(ready), ready=ready).first.seconds / 60
    assert 5 < minutes(0) < 5.7 and 2.5 < minutes(300) < 3 and minutes(511) < 1


def test_a_damaged_file_is_replaced_and_kept_aside(tmp_path):
    t = Try(tmp_path, ready=505)
    factory_file(tmp_path).write_bytes(WHOLE[:-700])
    assert not t.first.complete and t.first.count == 505
    t.run()
    assert t.result == WHOLE and (tmp_path / "library/factory-sounds.damaged.bin").read_bytes() == WHOLE[:-700]


def test_every_byte_is_in_the_log(tmp_path):
    t = Try(tmp_path, ready=510)
    t.run()
    log = next((tmp_path / "logs").glob("midi-*.txt")).read_text()
    assert "out c0" in log or "out c1" in log
    assert log.count("in  f0 00 00 0e 0e 0a") >= 2


def test_the_progress_says_where_it_is(tmp_path):
    t = Try(tmp_path, ready=400)
    t.run()
    steps = list(dict.fromkeys(p.step for p in t.seen))
    assert steps == [Step.LOOKING, Step.KEEPING, Step.CHANNEL, Step.SOUNDS, Step.RETURNING, Step.BACKUP]
    done = [p.done for p in t.seen]
    assert done == sorted(done) and 0 <= done[0] and done[-1] == 1
    sounds = [p for p in t.seen if p.step is Step.SOUNDS]
    assert [p.count for p in sounds] == list(range(400, 513))
    last = sounds[-1]
    assert (last.bank, last.number, last.name) == (4, 127, "Gunshot") and all(p.seconds >= 0 for p in sounds)


def test_the_time_left_follows_the_pace_of_this_keyboard(tmp_path):
    clock = [0.0]
    t = Try(tmp_path, ready=400)
    t.first.now, t.first.sleep = lambda: clock[0], lambda s: clock.__setitem__(0, clock[0] + s)
    t.run()
    sounds = {p.count: p.seconds for p in t.seen if p.step is Step.SOUNDS}
    pace = (sounds[420] - sounds[500]) / 80
    assert .15 < pace < .4 and sounds[500] < sounds[450] < sounds[420]


# --- stopping and going on

@pytest.mark.parametrize("step", list(Step))
@pytest.mark.parametrize("mode", [0, 1])
def test_stopped_at_any_point_the_qs7_is_as_it_was(tmp_path, step, mode):
    t = Try(tmp_path, ready=490)
    before = busy_player(t.sim, mode)
    t.when(lambda p: p.step is step and (step is not Step.SOUNDS or p.count == 500), t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    assert held(t.sim) == before and not t.backups


@pytest.mark.parametrize("mode", [0, 1])
def test_stopped_while_the_copy_is_being_made(tmp_path, mode):
    t = Try(tmp_path, ready=490)
    before = busy_player(t.sim, mode)
    keeping = []
    t.when(lambda p: p.step is Step.KEEPING and keeping.append(p) or len(keeping) == 8, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    assert held(t.sim) == before and len(keeping) == 8 and not list((tmp_path / "backups").rglob("*.syx"))


def test_stopped_before_it_began(tmp_path):
    t = Try(tmp_path)
    t.first.stop()
    with pytest.raises(Stopped):
        t.run()
    assert t.ports.sent == []


def test_what_has_been_read_is_kept_and_it_goes_on_from_there(tmp_path):
    t = Try(tmp_path)
    t.when(lambda p: p.count == 60, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    kept = t.kept.read_bytes()
    assert 60 * 350 <= len(kept) <= 62 * 350 and WHOLE.startswith(kept) and t.result is None
    assert FirstTime(tmp_path, t.ports).count == len(kept) // 350
    again = Try(tmp_path, ready=0)
    again.run()
    assert again.result == WHOLE and switches(again.sim) < 512 - 60 + 40
    assert min(p.count for p in again.seen if p.step is Step.SOUNDS) >= 60


def test_the_same_one_can_go_on_after_a_stop(tmp_path):
    t = Try(tmp_path, ready=480)
    t.when(lambda p: p.count == 490, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    t.run()
    assert t.result == WHOLE and len(t.backups) == 1


@pytest.mark.parametrize("spoil", [lambda b: b[:-100], lambda b: b[:-350] + bytes(350), lambda b: b[:-350] + b[:350]])
def test_a_file_cut_off_by_a_crash_costs_one_sound(tmp_path, spoil):
    t = Try(tmp_path, ready=500)
    t.kept.write_bytes(spoil(WHOLE[:500 * 350]))
    t.run()
    assert t.result == WHOLE and min(p.count for p in t.seen if p.step is Step.SOUNDS) == 499


def test_sounds_of_two_keyboards_are_never_mixed(tmp_path):
    t = Try(tmp_path, qs7(renamed()))
    t.kept.parent.mkdir()
    t.kept.write_bytes(WHOLE[:300 * 350])
    t.when(lambda p: p.count == 3, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    assert b"".join(renamed()[128:]).startswith(t.kept.read_bytes())


# --- cut off: a power cut, a restart of Windows, the Task Manager. Nothing more goes out then, and nobody puts anything back

class CutOff(BaseException):
    pass


def cut_off(t, at):
    """The program is gone at this message, or at the first progress for which `at` is true. The QS7 stays on."""
    send, count, gone = t.sim.send, [0], [False]

    def counted(m):
        count[0] += 1
        if at == count[0]:
            gone[0] = True
        if gone[0]:
            raise CutOff
        send(m)

    def out():
        gone[0] = True
        raise CutOff
    t.sim.send = counted
    if callable(at):
        t.when(at, out)
    try:
        t.run()
    except CutOff:
        return True
    finally:
        t.sim.send = send
    return False


NOTE = "backups/before/put-back.json"


@pytest.mark.parametrize("mode", [0, 1])
def test_cut_off_in_the_middle_the_next_start_puts_the_qs7_back(tmp_path, mode):
    """MIDI Program Select stayed changed for good, because the next start took it for the owner's own setting."""
    t = Try(tmp_path, ready=490)
    before = busy_player(t.sim, mode)
    assert not t.first.cut_off and cut_off(t, lambda p: p.count == 500)
    assert held(t.sim) != before and t.sim.glob[13] == 1 != before[4][13] and (tmp_path / NOTE).exists()
    again = Try(tmp_path, t.sim)
    assert again.first.cut_off
    again.run()
    assert again.result == WHOLE and held(t.sim) == before
    assert not (tmp_path / NOTE).exists() and not FirstTime(tmp_path, t.ports).cut_off


@pytest.mark.parametrize("mode", [0, 1])
def test_cut_off_at_any_message(tmp_path, mode):
    """Also in the first seconds, when it finds out what is playing."""
    for at in (*range(1, 48), *range(50, 330, 13)):
        t = Try(tmp_path / str(at), ready=508)
        before = busy_player(t.sim, mode)
        if not cut_off(t, at):
            break
        Try(t.home, t.sim).run()
        assert held(t.sim) == before and not (t.home / NOTE).exists(), at
    assert at > 200


def test_cut_off_while_it_is_put_back_all_the_sounds_are_there_already(tmp_path):
    t = Try(tmp_path, ready=508)
    before = busy_player(t.sim, 1)
    assert cut_off(t, lambda p: p.step is Step.RETURNING)
    again = Try(tmp_path, t.sim)
    assert again.first.complete and again.first.cut_off and not t.backups
    again.run()
    assert held(t.sim) == before and len(t.backups) == 1 and {p.step for p in again.seen} == {Step.LOOKING, Step.RETURNING, Step.BACKUP}


def test_a_note_nobody_can_read_stops_nothing(tmp_path):
    (tmp_path / "backups/before").mkdir(parents=True)
    for text in ("{", "[]", '{"select": 5}', '{"select": 5, "mix": "00", "kind": "", "program": "", "effects": "", "programs": [], "mix_effects": ""}'):
        (tmp_path / NOTE).write_text(text)
        assert not FirstTime(tmp_path, FakePorts.one(qs7())).cut_off
    t = Try(tmp_path, ready=508)
    before = busy_player(t.sim, 1)
    t.run()
    assert held(t.sim) == before and not (tmp_path / NOTE).exists()


# --- a loose plug in the first seconds

def losing(sim, lost):
    """Messages for which lost(count, message) is true never arrive."""
    send, count = sim.send, [0]

    def loose(m):
        count[0] += 1
        if not lost(count[0], m):
            send(m)
    sim.send = loose
    return lambda: setattr(sim, "send", send)


@pytest.mark.parametrize("mode", [0, 1])
@pytest.mark.parametrize("first", range(6, 40, 3))
def test_a_dropout_while_the_copy_is_made_leaves_no_trace(tmp_path, mode, first):
    """A single program was playing and the QS7 was left on a mix, and nothing was said about it."""
    t = Try(tmp_path, ready=508)
    before = busy_player(t.sim, mode)
    plug_in = losing(t.sim, lambda n, m: first <= n < first + 12)
    try:
        t.run()
    except Trouble as e:
        assert held(t.sim) == before or "could not be put back" in e.note, e.note
        plug_in()
        t.run()
    assert held(t.sim) == before


VOLUME_16 = c.edit_field(1, c.find_field("mix_channel", "Level", "Volume"), 0, channel=15)[:8]


@pytest.mark.parametrize("lost", [1, 2, 3])
@pytest.mark.parametrize("mode", [0, 1])
def test_one_lost_message_while_it_finds_out_what_is_playing(tmp_path, mode, lost):
    """Part 16 kept another volume, or a mix was taken for a program."""
    t, seen = Try(tmp_path, ready=508), []
    before = busy_player(t.sim, mode)
    losing(t.sim, lambda n, m: m[:8] == VOLUME_16 and m[8] >> 3 == 15 and (seen.append(m) or len(seen) == lost))
    t.run()
    assert held(t.sim) == before and seen


@pytest.mark.parametrize("which", range(1, 7))
def test_a_damaged_answer_does_not_become_his_setting(tmp_path, which):
    """MIDI Program Select is put back at the end, and the QS7 keeps it when it is switched off."""
    t, asked = Try(tmp_path, ready=508), []
    before, reply = busy_player(t.sim, 0), t.sim._reply

    def spoiled(m):
        if m[5] == c.GLOBAL:
            asked.append(m)
            if len(asked) == which:
                glob = bytearray(c.data_of(m))
                glob[13] = 9
                m = c.dump(c.GLOBAL, 0, bytes(glob))
        reply(m)
    t.sim._reply = spoiled
    t.run()
    assert held(t.sim) == before and len(asked) >= which


def test_when_he_has_gone_to_a_program_meanwhile_he_stays_there(tmp_path):
    """A mix was playing when it was cut off, and nothing but the volume of one part had been touched."""
    t = Try(tmp_path, ready=508)
    busy_player(t.sim, 1)
    assert cut_off(t, lambda p: p.step is Step.KEEPING and p.done > .02)
    t.sim.send(c.sysex(c.SELECT_MODE, 0))
    before = held(t.sim)
    Try(tmp_path, t.sim).run()
    assert before[0] == 0 and held(t.sim) == before


def test_another_mix_he_picks_between_two_tries_is_left_alone(tmp_path):
    t = Try(tmp_path, ready=508)
    busy_player(t.sim, 1)
    plug_in = losing(t.sim, lambda n, m: n >= 12)
    t.fails()
    plug_in()
    his = held(t.sim)[2]
    his = c.put(his, c.CHANNEL_BITS[3] + c.find_field("mix_channel", "Level", "Volume")["bit"], 7, 5)
    t.sim.mix = his
    t.run()
    assert t.sim.mix == his


# --- reading for certain

@pytest.mark.parametrize("fault", [{"stale_reads": 1}, {"stale_reads": 2}])
def test_a_keyboard_that_takes_its_time_is_not_misread(tmp_path, fault):
    t = Try(tmp_path, qs7(**fault), ready=480)
    t.kept.write_bytes(WHOLE[:480 * 350])
    t.run()
    assert t.result == WHOLE


def test_a_sound_change_that_gets_lost_is_done_again(tmp_path):
    t = Try(tmp_path, ready=480)
    for n in (485, 495, 505):
        t.when(lambda p, n=n: p.count == n, lambda: setattr(t.sim, "ignore_changes", 1))
    t.run()
    assert t.result == WHOLE


@pytest.mark.parametrize("press", [lambda sim: sim.send(c.sysex(c.SELECT_MODE, 1)), lambda sim: sim.glob.__setitem__(13, 3)])
def test_somebody_at_the_buttons_is_noticed(tmp_path, press):
    t = Try(tmp_path, ready=480)
    t.when(lambda p: p.count == 490, lambda: press(t.sim))
    t.run()
    assert t.result == WHOLE


def test_a_sound_picked_on_the_panel_in_between_is_not_taken_for_the_next_one(tmp_path):
    t, send, left = Try(tmp_path, ready=480), None, [0]
    send = t.sim.send

    def pressed(m):
        send(m)
        if m[0] & 0xF0 == 0xC0 and left[0]:
            left[0] -= 1
            t.sim.bank, t.sim.number = 1, 7
            t.sim._load_program()
    t.sim.send = pressed
    t.when(lambda p: p.count == 490, lambda: left.__setitem__(0, 1))
    t.run()
    assert t.result == WHOLE


def test_a_byte_changed_on_the_way_is_noticed(tmp_path):
    """The QS7's messages have no checksum, and cheap adapters are known to spoil long ones now and then."""
    class Noisy(SimPort):
        count = 0

        def start(self, receive):
            def heard(m):
                self.count += m[5] == c.EDIT_PROGRAM
                receive(m[:200] + bytes([m[200] ^ 4]) + m[201:] if m[5] == c.EDIT_PROGRAM and self.count % 7 == 0 else m)
            super().start(heard)
    t = Try(tmp_path, Noisy(real=True, stored=THEIRS), ready=470)
    t.run()
    assert t.result == WHOLE


def test_a_few_other_names_are_taken_when_the_keyboard_really_moved(tmp_path):
    """A QS7.1 may hold some other sounds."""
    stored = renamed(lambda i: i in (495, 500, 501))
    t = Try(tmp_path, qs7(stored), ready=490)
    t.run()
    assert t.result == b"".join(stored[128:])


def test_neighbours_with_the_same_name_that_is_not_on_the_list(tmp_path):
    stored = renamed(lambda i: i in (495, 496, 497), lambda i: "Twin")
    t = Try(tmp_path, qs7(stored), ready=490)
    t.run()
    assert t.result == b"".join(stored[128:])


@pytest.mark.parametrize("listen", [1, 7])
def test_a_keyboard_with_other_sounds_altogether(tmp_path, listen):
    stored = renamed()
    t = Try(tmp_path, qs7(stored, listen=listen))
    before = busy_player(t.sim, 1)
    t.run()
    assert t.result == b"".join(stored[128:]) and held(t.sim) == before
    assert Setup.load(tmp_path / "config.json").channel == listen
    assert switches(t.sim) < 512 + 100          # and it is not asked everything three times over


# --- trouble

def test_no_adapter(tmp_path):
    e = Try(tmp_path, ports=FakePorts([], ["Microsoft GS Wavetable Synth 0"])).fails(What.NO_ADAPTER)
    assert "adapter" in e.title and len(e.checks) > 1


def test_an_adapter_another_program_has(tmp_path):
    ports = FakePorts.one(qs7())
    ports.busy = {"UM-ONE 0", "UM-ONE 1"}
    e = Try(tmp_path, ports=ports).fails(What.BUSY)
    assert "UM-ONE is taken" in e.checks[0]


def test_several_names_that_are_taken(tmp_path):
    ins, outs = ["Mixer 0", "MIDISPORT 2x2 In A 1"], ["Mixer 1", "MIDISPORT 2x2 Out A 2"]
    ports = FakePorts(ins, outs, busy=ins + outs)
    e = Try(tmp_path, ports=ports).fails(What.BUSY)
    assert e.checks[0].startswith("Mixer, MIDISPORT 2x2 In A and MIDISPORT 2x2 Out A are taken. Close the other program")
    ports.busy = {"Mixer 0", "MIDISPORT 2x2 In A 1"}
    e = Try(tmp_path, ports=ports).fails(What.SILENT)
    assert any(check.startswith("Mixer and MIDISPORT 2x2 In A are taken by another program.") for check in e.checks)


def test_an_adapter_that_needs_a_moment_after_the_search(tmp_path):
    """The search has just let go of it."""
    t, plug, times = Try(tmp_path, ready=508), None, [0]
    plug = t.ports.open

    def slow(adapter):
        times[0] += 1
        if times[0] < 3:
            raise LinkError("in use")
        return plug(adapter)
    t.ports.open = slow
    t.run()
    assert t.result == WHOLE
    times[0] = -100
    t.kept.write_bytes(WHOLE)
    factory_file(tmp_path).unlink()
    t.fails(What.BUSY)


def test_a_silent_qs7(tmp_path):
    e = Try(tmp_path, qs7(silent=True)).fails(What.SILENT)
    assert "switched on" in e.checks[0] and any("other way round" in check for check in e.checks)


def test_an_adapter_that_spoils_every_answer(tmp_path):
    class Bad(SimPort):
        def start(self, receive):
            super().start(lambda m: receive(m[:-4] + b"\xF7"))
    Try(tmp_path, Bad()).fails(What.DAMAGED)


def test_general_midi_is_said_and_nothing_was_changed(tmp_path):
    t = Try(tmp_path, qs7(general_midi=True))
    e = t.fails(What.GENERAL_MIDI)
    assert "General MIDI" in e.title and {m[5] for m in t.sim.received} == {c.ASK_GLOBAL}


def test_a_qs7_that_answers_but_never_changes_its_sound(tmp_path):
    t = Try(tmp_path, qs7(dead=True))
    before = busy_player(t.sim, 1)
    t.fails(What.DEAF)
    assert held(t.sim) == before and t.result is None and not (tmp_path / "config.json").exists()


def test_one_that_stops_following_in_the_middle(tmp_path):
    t = Try(tmp_path, ready=480)
    before = busy_player(t.sim, 0)
    t.when(lambda p: p.count == 490, lambda: setattr(t.sim, "dead", True))
    t.fails(What.DEAF)
    assert t.kept.stat().st_size == 490 * 350 and held(t.sim) == before


def test_switched_off_in_the_middle_and_on_again(tmp_path):
    t = Try(tmp_path, ready=480)
    before = busy_player(t.sim, 1)
    t.when(lambda p: p.count == 490, lambda: setattr(t.sim, "silent", True))
    e = t.fails(What.QUIET)
    assert t.kept.stat().st_size == 490 * 350
    assert "could not be put back" in e.note and "Channel 4" in e.note      # its MIDI Program Select, that he may want to set by hand
    t.sim.silent = False
    t.run()
    assert t.result == WHOLE and held(t.sim) == before      # as before the first try, not as after it


def test_the_adapter_pulled_out_in_the_middle_and_back_in(tmp_path):
    t = Try(tmp_path, ready=480)
    before, ports = busy_player(t.sim, 0), (t.ports.ins, t.ports.outs)
    t.when(lambda p: p.count == 490, t.ports.unplug)
    assert "could not be put back" in t.fails(What.UNPLUGGED).note
    t.ports.ins, t.ports.outs = ports
    t.run()
    assert t.result == WHOLE and held(t.sim) == before


def test_a_folder_that_cannot_be_written_to(tmp_path, monkeypatch):
    t = Try(tmp_path, ready=505)
    before = busy_player(t.sim, 1)
    monkeypatch.setattr(firsttime, "write_new", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    e = t.fails(What.DISK)
    assert "No space left" in e.title + " ".join(e.checks) and held(t.sim) == before


def test_a_backup_that_does_not_arrive_whole_costs_only_the_backup(tmp_path):
    t = Try(tmp_path, ready=505)
    t.sim.lose_in_backup = 40
    t.first.backup_timeout = .01
    before = busy_player(t.sim, 1)
    t.fails(What.BACKUP)
    assert t.result == WHOLE and t.first.complete and not t.backups and held(t.sim) == before
    t.sim.lose_in_backup = 0
    t.sim.received.clear()
    t.run()
    assert len(t.backups) == 1 and switches(t.sim) == 0         # nothing is read again


def test_a_mistake_in_the_program_is_told_too_and_the_qs7_put_back(tmp_path, monkeypatch):
    t = Try(tmp_path, ready=505)
    before = busy_player(t.sim, 1)
    monkeypatch.setattr(FirstTime, "_sounds", lambda self, qs7: 1 / 0)
    e = t.fails(What.MISTAKE)
    assert isinstance(e.__cause__, ZeroDivisionError) and held(t.sim) == before


def test_the_port_is_free_again_after_any_ending(tmp_path):
    t = Try(tmp_path, ready=505)
    closed = []
    plug = t.ports.open
    t.ports.open = lambda adapter: (lambda port: setattr(port, "close", lambda: closed.append(1)) or port)(plug(adapter))
    t.when(lambda p: p.count == 507, t.first.stop)
    with pytest.raises(Stopped):
        t.run()
    t.run()
    assert closed == [1, 1]


def test_every_trouble_has_plain_words(tmp_path):
    for what in What:
        e = Trouble(what, "UM-ONE")
        words = " ".join((e.title, *e.checks))
        assert e.title and e.checks and "{" not in words and "\N{EM DASH}" not in words
        assert all(check.endswith((".", "?")) for check in e.checks)
